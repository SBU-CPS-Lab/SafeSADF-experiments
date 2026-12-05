"""Problem files of the conference experiments, written at run time.

The evaluator and the independent checker read the same files, so every
problem of an experiment is written to disk before it is used: a problem
file (YAML) that names the application graphs, WCET tables, catalogue and
cost model by absolute paths (in `inputs/` or in the SafeSADF checkout of
`paths.SAFESADF`), and the platform, safety specification and design
constraints that the experiment sets, written beside it. Problems go to
`results/tmp/problems/<name>/` (not tracked); a problem with the same name
and the same content is not rewritten.

Values written here are illustrative and listed in PARAMETERS.md:

- the platform: an input/output card (slot 0) and channel cards, one core
  each, every card its own fault containment region; core modes `default`
  and `slow` (half the speed: the WCET tables give twice the times), as
  SafeSADF/data/risk/platform.xml; card 10, core 5 (`default`) or 3 (`slow`)
  monetary units; 1000 units of memory; SIL up to 4;
- the risk parameters (`<risk>`) and failure rates, when given.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

import paths

CONF_INPUTS = paths.INPUTS / "conf"
DATA = paths.SAFESADF / "data"
LIBRARY_CATALOGUE = DATA / "patterns_modes.yaml"
COST_MODEL = DATA / "cost_model.xml"
PROBLEMS = paths.TMP / "problems"


def _write(path: Path, text: str) -> None:
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def _num(x: float | int) -> str:
    return repr(float(x)) if isinstance(x, float) else str(x)


MODES = {"default": '      <mode name="default" cycle="1" dynPower="10" area="1" monetary="5"/>\n',
         "slow": '      <mode name="slow" cycle="2" dynPower="4" area="1" monetary="3"/>\n'}


def platform_xml(io_cards: int, channel_cards: int, io_rate: float | None = None,
                 channel_rate: float | None = None,
                 modes: Sequence[str] = ("default", "slow")) -> str:
    """An io card template and a channel card template (see the module
    docstring). Slots 0 .. io_cards-1 are io cards, the rest channel cards.
    `modes` are the core modes offered (`default` only: as the case study's
    platform, SafeSADF/data/case_study/platform.xml)."""
    def template(name: str, count: int, rate: float | None) -> str:
        r = "" if rate is None else f' failure_rate="{_num(rate)}"'
        return (f'  <fcr_template name="{name}" max_instances="{count}" monetary="10"{r}>\n'
                '    <processor model="core" count="1" max_sil="4" mem="1000"\n'
                '               partitionable="false" partition_cost="0">\n'
                + "".join(MODES[m] for m in modes) +
                '    </processor>\n'
                '  </fcr_template>\n')
    body = template("io", io_cards, io_rate) if io_cards else ""
    body += template("channel", channel_cards, channel_rate)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!-- Written by problems.py; illustrative values (PARAMETERS.md). -->\n'
            f'<platform name="cards">\n{body}</platform>\n')


def safety_xml(sil: Mapping[str, int], fault_model: str = "random_hw",
               risk: Mapping[str, float] | None = None) -> str:
    """Fault unit `fcr`, SIL 0 and loss reaction `fail_safe` by default; the
    SIL of the actors named; the risk parameters, if given."""
    actors = "".join(f'  <actor name="{a}" sil="{s}"/>\n' for a, s in sorted(sil.items()))
    r = ""
    if risk is not None:
        attrs = " ".join(f'{k}="{_num(v)}"' for k, v in risk.items())
        r = f"  <risk {attrs}/>\n"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!-- Written by problems.py; illustrative values (PARAMETERS.md). -->\n'
            f'<safety fault_model="{fault_model}" fault_unit="fcr">\n'
            f'  <default sil="0"/>\n{actors}{r}</safety>\n')


def constraints_xml(app: str, period: int, pst: int | float | None = None) -> str:
    """A period bound for the nominal, operational, degraded and fail-safe
    modes, and a process safety time if given."""
    p = "" if pst is None else f' process_safety_time="{_num(pst)}"'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!-- Written by problems.py; illustrative values (PARAMETERS.md). -->\n'
            '<designConstraints>\n'
            f'  <constraint app_name="{app}" period="{period}" degraded_period="{period}"'
            f' fail_safe_period="{period}"{p}/>\n'
            '</designConstraints>\n')


def catalogue_with(records: Sequence[Path], name: str) -> Path:
    """SafeSADF's library with the records of the given YAML files appended."""
    spec = yaml.safe_load(LIBRARY_CATALOGUE.read_text())
    for r in records:
        spec["patterns"].append(yaml.safe_load(r.read_text()))
    out = PROBLEMS / "_catalogues"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.yaml"
    _write(path, yaml.safe_dump(spec, sort_keys=False))
    return path


def wcet_with(base: Path, extra: Path, name: str) -> Path:
    """The WCET table `base` with the mappings of `extra` appended, written
    to `results/tmp/problems/_wcets/<name>.xml`. A task type in both is an
    error."""
    import xml.etree.ElementTree as ET
    tb, te = ET.parse(base).getroot(), ET.parse(extra).getroot()
    have = {m.get("task_type") for m in tb.findall("mapping")}
    both = sorted(have & {m.get("task_type") for m in te.findall("mapping")})
    if both:
        raise ValueError(f"{extra}: task types already in {base}: {both}")
    for m in te.findall("mapping"):
        tb.append(m)
    out = PROBLEMS / "_wcets"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.xml"
    _write(path, '<?xml version="1.0" encoding="UTF-8"?>\n'
           f"<!-- Written by problems.py: {base.name} with the mappings of {extra.name} "
           "(PARAMETERS.md). -->\n" + ET.tostring(tb, encoding="unicode") + "\n")
    return path


def write_problem(name: str, applications: Sequence[Path], wcet: Path, platform: str,
                  safety: str, constraints: str, catalogue: Path = LIBRARY_CATALOGUE,
                  problem_name: str | None = None) -> Path:
    """Write a problem directory and return the path of its problem file."""
    where = PROBLEMS / name
    where.mkdir(parents=True, exist_ok=True)
    _write(where / "platform.xml", platform)
    _write(where / "safety.xml", safety)
    _write(where / "desConst.xml", constraints)
    spec = {"name": problem_name or name.split("/")[0],
            "applications": [str(Path(a).resolve()) for a in applications],
            "platform": "platform.xml", "wcet": str(Path(wcet).resolve()),
            "constraints": "desConst.xml", "safety": "safety.xml",
            "patterns": str(Path(catalogue).resolve()), "cost_model": str(COST_MODEL)}
    path = where / "problem.yaml"
    _write(path, "# Written by problems.py\n" + yaml.safe_dump(spec, sort_keys=False))
    return path
