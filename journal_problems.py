"""Problem files of the journal experiments, written at run time.

As `problems.py` does for the conference: a problem is written to
`results/tmp/problems/journal/<name>/` (not tracked) before it is used, names
SafeSADF's files in the checkout of `paths.SAFESADF`, and is rewritten only
when its content changes. Values: `inputs/journal/` and PARAMETERS.md.

- `problem(app, loss, bound, pst)`: RASTA, Sobel, JPEG or the case study with
  the library of patterns with modes. The case study is the one of C4 (five
  channel cards, and times for the dual 2-of-2): the case study that comes
  with SafeSADF admits triple modular redundancy only, so it has no variants
  to choose from.
- `static(name)`: SafeDSE's instances with a proven total-cost optimum.
- `generated(actors, seed, kind)`: a graph of SafeSADF's generator, written
  to `build/graphs/`;
- `sdf3_model(name)`: a model of SDF3's testbench with application scenarios,
  one actor of it protected, as C6's `mp3decoder`.
"""
from __future__ import annotations

import functools
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

import paths
import problems as P

INPUTS = paths.INPUTS / "journal"
DATA = paths.SAFESADF / "data"
CASE = "case_study"
APPLICATIONS = ("rasta", "sobel", "jpeg", CASE)
GRAPHS = paths.ROOT / "build" / "graphs"

#: SafeDSE's instances: platform, WCET table, safety specification, catalogue
#: (SafeDSE/tools/build_all.sh), and the proven least total cost
STATIC = {
    "f_both3": ("mixed_3type", "WCETs_3type", "safety_fm_both", "patterns", 3406),
    "f_random_hw": ("mixed_noiso", "WCETs_mixed", "safety_fm_random_hw", "patterns", 3349),
    "v_nvp": ("mixed_4type", "WCETs_4type", "safety_fm_both", "patterns_explicit_voter_demo",
              5680),
    "p_rasta": ("mixed", "WCETs_mixed", "safety_rasta", "patterns", 3330),
    "d_random_hw": ("mixed_noiso", "WCETs_mixed", "safety_rasta_random_hw", "patterns", 1857),
    "d_systematic_sw": ("mixed_noiso", "WCETs_mixed", "safety_rasta_systematic_sw", "patterns",
                        1846),
    "f_sw3": ("mixed_3type", "WCETs_3type", "safety_fm_systematic_sw", "patterns", 3365),
}


@functools.cache
def bounds() -> dict:
    return yaml.safe_load((INPUTS / "bounds.yaml").read_text())


def _constraints(apps: dict[str, tuple[int | None, int | None]]) -> str:
    lines = ""
    for name, (bound, pst) in apps.items():
        limit = "" if pst is None else f' process_safety_time="{pst}"'
        period = -1 if bound is None else bound
        lines += f'  <constraint app_name="{name}" period="{period}"{limit}/>\n'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- Written by journal_problems.py '
            f'(PARAMETERS.md). -->\n<designConstraints>\n{lines}</designConstraints>\n')


def problem(app: str, loss: str = "drop", bound: int | None = None,
            pst: int | None = None) -> Path:
    """The problem file of an application with the pattern library. `loss` is
    `drop` or `recover`; for the case study `drop` keeps its own
    specification (`drop` for Log and Shar, `fail_safe` elsewhere). `bound` is
    the period bound of every mode, `pst` the process safety time (of `uav` in
    the case study)."""
    if loss not in ("drop", "recover"):
        raise ValueError(f"loss {loss!r}")
    name = f"journal/{app}_{loss}_b{bound or 0}_t{pst or 0}"
    if app == CASE:
        return _case_problem(name, loss, bound, pst)
    from journal_inputs import APPS, PLATFORM, graph
    safety = INPUTS / app / ("safety.xml" if loss == "drop" else "safety_recover.xml")
    return P.write_problem(name, [APPS[app][0]], INPUTS / app / "WCETs.xml",
                           PLATFORM.read_text(), safety.read_text(),
                           _constraints({graph(app).name: (bound, pst)}), problem_name=app)


def _case_problem(name: str, loss: str, bound: int | None, pst: int | None) -> Path:
    import conf_case as C
    safety = (C.CASE / "safety.xml").read_text()
    if loss == "recover":
        b = bounds()[CASE]
        safety, n = re.subn(r'loss="(fail_safe|drop)"', 'loss="recover"', safety)
        safety, m = re.subn(r"(\s*<risk )", f'\n  <recovery restart="{b["restart"]}" '
                            f'transfer="{b["transfer"]}"/>\\1', safety, count=1)
        if n != 3 or m != 1:
            raise ValueError(f"{C.CASE / 'safety.xml'}: unexpected loss reactions")
    platform = P.platform_xml(1, C.CHANNEL_CARDS, C.IO_RATE, C.CHANNEL_RATE, ("default",))
    return P.write_problem(name, [C.CASE / "uav.fsmsadf.xml", C.CASE / "video.sdf.xml"],
                           C.wcets(), platform, safety,
                           _constraints({"uav": (bound, pst), "video": (bound, None)}),
                           problem_name=CASE)


def static(name: str) -> Path:
    """One of SafeDSE's instances with the catalogue of static patterns."""
    platform, wcets, safety, catalogue, _ = STATIC[name]
    return P.write_problem(f"journal/{name}", [DATA / "apps" / "c_rasta.hsdf.xml"],
                           DATA / f"{wcets}.xml",
                           (DATA / "platform" / f"{platform}.xml").read_text(),
                           (DATA / f"{safety}.xml").read_text(),
                           _constraints({"c_rasta": (None, None)}),
                           catalogue=DATA / f"{catalogue}.yaml", problem_name=name)


def generated(actors: int, seed: int, kind: str = "static") -> Path:
    """`static.yaml` or `modes.yaml` of a generated graph (default parameters
    of SafeSADF's generator), generated when absent."""
    out = GRAPHS / f"n{actors}_s{seed}"
    if not (out / f"{kind}.yaml").exists():
        env = {**os.environ, "PYTHONPATH": str(paths.SAFESADF / "src")}
        subprocess.run([sys.executable, str(paths.SAFESADF / "tools" / "generate_graph.py"),
                        "--actors", str(actors), "--seed", str(seed), "--out", str(out)],
                       check=True, env=env)
    return out / f"{kind}.yaml"


SDF3_MODELS = {"mp3decoder": ("mp3decoder.xml", "arm7"),
               "susan": ("fsmsadf-susan.xml", "microblaze")}
SDF3_CARDS = 5          # channel cards, besides one io card


def sdf3_model(name: str) -> Path:
    """A testbench model of SDF3 on an io card and `SDF3_CARDS` channel cards,
    its largest actor without a self-loop at SIL 2 and protected by the duplex
    standby, every other actor at SIL 0 and unprotected (`derive_sdf3.py`)."""
    import derive_sdf3
    from safesadf.model.fsmsadf_input import parse_scenario_app
    source, processor = SDF3_MODELS[name]
    d = derive_sdf3.derive(derive_sdf3.TESTBENCH / "analysis" / source, name,
                           paths.ROOT / "build" / "journal" / name, processor)
    app = parse_scenario_app(str(d["file"])).name
    return P.write_problem(f"journal/{name}", [d["file"]], d["wcet"],
                           P.platform_xml(1, SDF3_CARDS, modes=("default",)), P.safety_xml({d["protected"]: 2}),
                           _constraints({app: (None, None)}), problem_name=name)
