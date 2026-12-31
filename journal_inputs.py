#!/usr/bin/env python3
"""Write the inputs of the journal experiments, `inputs/journal/`.

RASTA, Sobel and the JPEG encoder come with SafeSADF, but their time tables
lack the components of the pattern library (detectors, standbys, takeovers,
...), so the library offers them no hot, warm or cold standby. This script
writes, per application, for the platform `mixed_3type` of SafeSADF:

- `WCETs.xml`: the time of every actor and of every component that the
  library can give it, on every core type and mode. An actor's time is its
  nominal time in the application graph times the mode's cycle factor,
  rounded to the nearest whole number (the rule of SafeDSE's
  `tools/mkwcets.py`: the rows of RASTA are those of SafeSADF's
  `data/WCETs_3type.xml`). A component's nominal time is its factor
  (`COMPONENT_FACTORS` of SafeSADF's `tools/generate_graph.py`) times the
  actor's, rounded up, and its time that times the cycle factor, rounded up;
- `safety.xml`: the SIL of every actor, loss reaction `drop`;
- `safety_recover.xml`: the same with the loss reaction `recover` and the
  migration delay;

and `bounds.yaml`: period bounds, process safety times and migration delays
of all applications. Every value is illustrative; PARAMETERS.md has the
sources. The same SafeSADF commit gives the same files, byte for byte.

    python3 journal_inputs.py            # write the files
    python3 journal_inputs.py --check    # compare with the files, write nothing
    python3 journal_inputs.py --table    # admissible patterns and variants per actor
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from fractions import Fraction
from math import ceil
from pathlib import Path

import yaml

import paths

OUT = paths.INPUTS / "journal"
DATA = paths.SAFESADF / "data"
PLATFORM = DATA / "platform" / "mixed_3type.xml"
LIBRARY = DATA / "patterns_modes.yaml"

#: application -> graph, SIL per actor (default 1) and where the SILs come from
APPS = {
    "rasta": (DATA / "apps" / "c_rasta.hsdf.xml", {"frontEnd": 3, "compJah": 3, "backEnd": 2},
              "as SafeDSE's safety_rasta.xml"),
    "sobel": (DATA / "rosvall" / "a_sobel.hsdf.xml", {"get_pixel": 3, "abs": 2},
              "get_pixel as SafeDSE's safety_sobel3.xml; abs is added here, so that an actor "
              "of SIL 2\n     has the hot, warm and cold duplex"),
    "jpeg": (DATA / "apps" / "jpeg_r3.sdf.xml", {"getImage": 3, "Huffman": 2},
             "as SafeDSE's safety_jpeg.xml, which names the first copies of the single-rate "
             "graph;\n     here the SIL holds for every firing"),
}
BOUND_FACTORS = (Fraction(1), Fraction(5, 4), Fraction(3, 2))   # x the least period
PST_FACTORS = (Fraction(1), Fraction(3, 2), Fraction(2), Fraction(3))   # x the period bound
RESTART_FACTOR = Fraction(3, 2)     # x the mean time of the actors
TRANSFER = 1                        # per unit of state
CASE_BOUND = 50                     # Medina et al., Sec. IV.A
CASE_TIMES = (5, 20, 20, 5, 5, 5)   # Avoid, Nav, Stab, Log, Shar, Video; the larger of lo and hi


def generator():
    """SafeSADF's `tools/generate_graph.py` as a module."""
    path = paths.SAFESADF / "tools" / "generate_graph.py"
    spec = importlib.util.spec_from_file_location("generate_graph", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_graph"] = module          # its dataclass looks itself up
    spec.loader.exec_module(module)
    return module


def head(text: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f"<!-- Written by journal_inputs.py. {text} -->\n")


def graph(app: str):
    from safesadf.model.sdf import parse_sdf
    return parse_sdf(APPS[app][0])


def wcet_xml(app: str) -> str:
    gen = generator()
    modes = gen.platform_modes(PLATFORM)
    templates = gen.component_keys("<owner>", [LIBRARY])
    lines = []
    for a in graph(app).actors:
        rows = [(a.type, [max(1, round(a.exec_time * float(c))) for _, _, c in modes])]
        for key in templates:
            nominal = ceil(a.exec_time * gen.COMPONENT_FACTORS[key.replace("<owner>", "")])
            rows.append((key.replace("<owner>", a.type), [ceil(nominal * c) for _, _, c in modes]))
        for key, times in rows:
            lines.append(f'  <mapping task_type="{key}">')
            lines += [f'    <wcet processor="{core}" mode="{mode}" wcet="{t}"/>'
                      for (core, mode, _), t in zip(modes, times)]
            lines.append("  </mapping>")
    return (head("Illustrative times: the actors' nominal times by the\n     platform's cycle "
                 "factors, the pattern components by the factors of SafeSADF's\n     "
                 "tools/generate_graph.py. Not measurements. PARAMETERS.md.")
            + "<WCET_table>\n" + "\n".join(lines) + "\n</WCET_table>\n")


def restart(times) -> int:
    """The migration delay: `RESTART_FACTOR` times the mean time, rounded up."""
    return ceil(RESTART_FACTOR * Fraction(sum(times), len(times)))


def safety_xml(app: str, loss: str) -> str:
    _, sil, source = APPS[app]
    actors = "".join(f'  <actor name="{a}" sil="{s}"/>\n' for a, s in sil.items())
    recovery = ""
    if loss == "recover":
        times = [a.exec_time for a in graph(app).actors]
        recovery = f'  <recovery restart="{restart(times)}" transfer="{TRANSFER}"/>\n'
    return (head(f"Illustrative. SILs: {source}.")
            + '<safety fault_model="random_hw" fault_unit="fcr" cost_profile="myklebust2015" '
            f'allow_promotion="true">\n  <default sil="1" loss="{loss}"/>\n{actors}{recovery}'
            "</safety>\n")


def pst(bound: int, factor: Fraction) -> int:
    """`factor` periods of `bound`, rounded up, plus 1: a takeover that takes
    exactly that long is in time also with SDF3's tolerance."""
    return ceil(bound * factor) + 1


def bounds_yaml() -> str:
    doc = {}
    for app in APPS:
        times = [a.exec_time for a in graph(app).actors]
        least = max(times)
        doc[app] = {"least_period": least,
                    "bounds": {f"{float(f):.2f}": ceil(least * f) for f in BOUND_FACTORS},
                    "restart": restart(times), "transfer": TRANSFER}
    doc["case_study"] = {"bounds": {"1.00": CASE_BOUND}, "restart": restart(CASE_TIMES),
                         "transfer": TRANSFER}
    for d in doc.values():
        d["process_safety_time"] = {
            k: {f"{float(f):.1f}": pst(b, f) for f in PST_FACTORS} for k, b in d["bounds"].items()}
    return ("# Written by journal_inputs.py. Illustrative, except the case study's period\n"
            "# bound (Medina, Borde and Pautet, SIES 2016, Sec. IV.A). PARAMETERS.md.\n"
            "# least_period: the largest time of an actor on the fastest core, which no\n"
            "#   design can go below; bounds: factor -> period bound;\n"
            "# process_safety_time: bound factor -> number of periods -> bound on the latency\n"
            "#   (that many period bounds, plus 1).\n" + yaml.safe_dump(doc, sort_keys=False))


def files() -> dict[Path, str]:
    out = {OUT / "bounds.yaml": bounds_yaml()}
    for app in APPS:
        out[OUT / app / "WCETs.xml"] = wcet_xml(app)
        out[OUT / app / "safety.xml"] = safety_xml(app, "drop")
        out[OUT / app / "safety_recover.xml"] = safety_xml(app, "recover")
    return out


def admissible_table() -> list[str]:
    """Per actor the patterns and variants that SafeSADF's decoder offers it."""
    import journal_problems as J
    from safesadf.decode import Decoder
    from safesadf.model import load_problem
    lines = ["| Application | Actor | SIL | Admissible patterns (variants) |", "|---|---|---|---|"]
    for app in J.APPLICATIONS:
        p = load_problem(J.problem(app))
        layout = Decoder(p).layout
        for owner, choices in layout.alleles().items():
            found: dict[str, list[str]] = {}
            for c in choices:
                found.setdefault(c.pattern, []).append(c.variant)
            text = ", ".join(k if v == ["default"] else f"{k} ({', '.join(v)})"
                             for k, v in found.items())
            graph_name, actor = owner.split(".")
            lines.append(f"| {app} | {actor} | {p.required_sil(graph_name, actor)} | {text} |")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="compare, write nothing")
    ap.add_argument("--table", action="store_true", help="print the admissible patterns")
    a = ap.parse_args()
    if a.table:
        print("\n".join(admissible_table()))
        return 0
    different = 0
    for path, text in files().items():
        same = path.exists() and path.read_text() == text
        if a.check:
            different += not same
            print(f"{'same     ' if same else 'DIFFERENT'} {path.relative_to(paths.ROOT)}")
        elif not same:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {path.relative_to(paths.ROOT)}")
    return 1 if different else 0


if __name__ == "__main__":
    raise SystemExit(main())
