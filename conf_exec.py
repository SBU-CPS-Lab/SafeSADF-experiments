"""Execution check of the takeover latency.

Designs (each analysed with SDF3 and checked by the independent checker at
the pinned tool commit, files in runs/conf/ec2/<design>/):

- `risk_cold`, `risk_cold_slow`, `risk_hot`: the duplex standby of
  SafeSADF/data/risk in the io layout (source, detector and sink on the io
  card), the spare's core in mode `default` or `slow` (C5's designs; the
  running example of the conference paper, latency 43 and 78);
- `lib_<pattern>_<variant>`: every record and variant of the pattern
  library on the reference chain, card layout (C1a's designs);
- `case_reference`: the UAV case study's own design
  (SafeSADF/data/case_study/uav.design.json) on its own problem.

For every application and fault unit with a takeover latency, and for every
application without a fault (control), runs of the execution of
`exec_sim.py` (which imports nothing from SafeSADF) under two source models
and five time regimes, one row per batch of runs and seed.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path

import paths
from harness import Table, run_all

WORKERS = max(1, (os.cpu_count() or 2) - 1)
RUNS = paths.RUNS / "conf" / "ec2"
RUNS_PER_ROW = int(os.environ.get("EC2_RUNS", "1000"))
SEED0 = 3001
# (regime, fraction of the WCET) of the time regimes
REGIMES = (("wcet", "1"), ("uniform", "1/2"), ("uniform", "1/10"), ("two_point", "1/10"),
           ("fast_then_slow", "1/10"))
SOURCES = ("self_timed", "time_triggered")

RISK_DESIGNS = {"risk_cold": ("cold", "default"), "risk_cold_slow": ("cold", "slow"),
                "risk_hot": ("hot", "default")}

KEY = ["design", "app", "unit", "source", "regime", "fraction", "seed"]
FIELDS = ["runs", "measured_runs", "check_ok", "check_failed", "late", "L_exact", "L_reported",
          "mu_exact", "lat_nom", "lat_nom_fsm", "lat_nom_checker", "lat_nom_sdf3",
          "lat_nom_match", "mode_periods_sim", "periods_match", "output_lost_sim",
          "output_lost_checker", "lost_rule_match", "skipped_runs", "no_output_runs",
          "late_before", "gap_real_max", "gap_real_min", "gap_real_mean", "gap_due_max",
          "gap_due_min", "gap_due_mean", "first_gap_real_max", "at_bound_real", "at_bound_due",
          "exceed_real", "exceed_due", "excess_real_max", "excess_due_max", "post_gap_max",
          "slack_min", "slack_negative", "validated_by"]


# ---------------------------------------------------------------------------
# Independence of the simulator
# ---------------------------------------------------------------------------
def independent() -> None:
    """exec_sim.py imports nothing from SafeSADF: by its source (every import
    statement) and by a fresh interpreter that imports it."""
    src = (paths.ROOT / "exec_sim.py").read_text()
    for node in ast.walk(ast.parse(src)):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        for n in names:
            if n.split(".")[0] in ("safesadf", "paths", "harness", "designs", "problems"):
                raise SystemExit(f"ec2: exec_sim.py imports {n}")
    code = ("import sys, exec_sim; bad = [m for m in sys.modules if m.split('.')[0] == "
            "'safesadf']; sys.exit(1 if bad else 0)")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    if subprocess.run([sys.executable, "-c", code], cwd=paths.ROOT, env=env).returncode:
        raise SystemExit("ec2: importing exec_sim loads safesadf")


# ---------------------------------------------------------------------------
# Designs
# ---------------------------------------------------------------------------
def _library_specs() -> list[tuple[str, str]]:
    from conf_library import CLAIMS, library_problem, variants
    return [(p, v) for p in CLAIMS for v in variants(library_problem(p), p)]


def design_ids() -> list[str]:
    return (list(RISK_DESIGNS) + [f"lib_{p}_{v}" for p, v in _library_specs()]
            + ["case_reference"])


def prepare(design: str) -> dict:
    """Build, analyse and check a design (once); return its file paths."""
    where = RUNS / design
    files = {"problem": where / "problem.txt", "design": where / "design.json",
             "evaluation": where / "evaluation.json", "check": where / "check.json",
             "meta": where / "meta.json"}
    if all(f.exists() for f in files.values()) and \
            "lat_nominal_sdf3" in json.loads(files["meta"].read_text()):
        return {k: (Path(v.read_text().strip()) if k == "problem" else v)
                for k, v in files.items()}
    where.mkdir(parents=True, exist_ok=True)
    from conf_library import analyse_and_check
    if design in RISK_DESIGNS:
        from conf_dtmc import design_of, problem
        prob = problem("iec")
        d = design_of(prob, *RISK_DESIGNS[design])
    elif design.startswith("lib_"):
        from conf_library import library_problem, own_layout
        from designs import active, build, topological_base
        pattern, variant = next((p, v) for p, v in _library_specs()
                                if design == f"lib_{p}_{v}")
        prob = library_problem(pattern)
        act = active(prob, "chain", {"Src": "none", "P": pattern, "K": "none"})
        d = build(prob, act, {"Src": ("none", "default"), "P": (pattern, variant),
                              "K": ("none", "default")}, topological_base(act, own_layout(act)))
    elif design == "case_reference":
        from safesadf.design import Design
        case = paths.SAFESADF / "data" / "case_study"
        prob = case / "case_study.yaml"
        d = Design.load(case / "uav.design.json")
    else:
        raise SystemExit(f"ec2: unknown design {design}")
    res = analyse_and_check(Path(prob), d, where)
    v, t = res["verdict"], res["analysis"].timing
    late = {app: sorted(t.late(app)) for app in {x.application for x in t.latencies}}
    failed = v.get("failed", []) + ([v["error"]] if "error" in v else [])
    # rule: a design that misses its process safety time fails exactly
    # the `latency` records of its late units; anything else stops here
    pat = re.compile(r"latency (\S+) on loss of (\S+): the takeover latency \S+ exceeds "
                     r"the process safety time \S+")
    missed = {(m.group(1), m.group(2)) for m in map(pat.fullmatch, failed) if m}
    if len(missed) != len(failed) or missed != {(a, u) for a, us in late.items() for u in us}:
        raise SystemExit(f"ec2: design {design} fails the checker: {failed}")
    # SDF3's lat(nominal^w) per application and unit, relative to its reference
    nominal = {}
    for x in t.latencies:
        nominal.setdefault(x.application, {})[x.unit] = x.nominal
    files["meta"].write_text(json.dumps({"check_ok": bool(v.get("ok")), "check_failed": failed,
                                         "late": late, "lat_nominal_sdf3": nominal},
                                        indent=1) + "\n")
    files["problem"].write_text(str(Path(prob).resolve()) + "\n")
    return {**files, "problem": Path(prob).resolve()}


def tasks(designs: dict[str, dict]) -> Iterator[dict]:
    seed = SEED0
    for design, f in designs.items():
        ev = json.loads(Path(f["evaluation"]).read_text())
        units = {app: sorted(us) for app, us in ev.get("latency", {}).items()}
        apps = sorted(ev["period"])
        for app in apps:
            for unit in ["none"] + units.get(app, []):
                for source in SOURCES:
                    for regime, frac in REGIMES:
                        yield {"design": design, "app": app, "unit": unit, "source": source,
                               "regime": regime, "fraction": frac, "seed": seed,
                               "files": {k: str(v) for k, v in f.items()}}
                        seed += 1


def run_task(task) -> dict:
    """One row (in a worker process: imports exec_sim only)."""
    import exec_sim
    f = task["files"]
    unit = None if task["unit"] == "none" else task["unit"]
    row = exec_sim.run_row(f["problem"], f["design"], f["evaluation"], f["check"], task["app"],
                           unit, task["source"], task["regime"], task["fraction"],
                           int(task["seed"]), RUNS_PER_ROW)
    if unit is not None:
        ev = json.loads(Path(f["evaluation"]).read_text())
        row["L_reported"] = repr(ev["latency"][task["app"]][unit])
    meta = json.loads(Path(f["meta"]).read_text())
    row.update(check_ok=meta["check_ok"], check_failed=meta["check_failed"],
               late=meta["late"].get(task["app"], []), validated_by="checker")
    # SDF3's lat(nominal^w): the same for every unit of an application
    sdf3 = meta["lat_nominal_sdf3"].get(task["app"], {})
    x = sdf3.get(unit) if unit is not None else next(iter(sdf3.values()), None)
    row["lat_nom_sdf3"] = "" if x is None else repr(x)
    # where the checker's record does not state lat(nominal^w) (a design that
    # misses its PST), the simulator's is compared with SDF3's, which is
    # measured against the raised reference and carries six digits
    if task["source"] == "self_timed" and row["lat_nom_match"] == "" and x is not None:
        ref = json.loads(Path(f["evaluation"]).read_text())["latency_reference"][task["app"]]
        lat = Fraction(row["lat_nom"])
        tol = exec_sim.LAT_HORIZON * abs(Fraction(ref) - Fraction(row["mu_exact"])) \
            + Fraction(1, 10 ** 5) * max(1, abs(lat))
        row["lat_nom_match"] = abs(Fraction(x) - lat) <= tol
    return row


def ec2() -> int:
    """Execution check of every design, application and unit, both source models, all
    regimes."""
    independent()
    designs = {d: prepare(d) for d in design_ids()}
    table = Table(paths.CONF_RESULTS / "ec2_exec.csv", KEY, FIELDS)
    return run_all(table, tasks(designs), run_task, workers=WORKERS, quiet=True)
