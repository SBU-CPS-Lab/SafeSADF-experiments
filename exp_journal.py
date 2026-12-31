"""Experiments of the journal paper: results in `results/journal/`.

The registry of the suite, read by `harness.py` as `exp_conf.py`'s. An
experiment has a module of its own, `journal_<name>.py`, that uses `harness`
(`Table`, `run_all`, the checker) and the problems of `journal_problems.py`.

`least_period` confirms the period on which the period bounds are based
(`inputs/journal/bounds.yaml`): the largest time of an actor on the fastest
core is a lower bound for every design, and a design that reaches it, with
every replica firing, shows that it is the least. The design comes from a
search for the period alone; SafeSADF's checker recomputes its period
exactly.
"""
from __future__ import annotations

import shutil

import paths
from exp_conf import _lazy
from harness import Table, run_all

LEAST_FIELDS = ["least_period", "period_exact", "reached", "evaluation", "evaluations", "cores",
                "total_cost", "check_ok"]
LEAST_EVALUATIONS = 6000
LEAST_SEED = 901


def _run_least(task) -> dict:
    import json

    import journal_problems as J
    from safesadf.search import Settings, run
    app = task["application"]
    out = paths.RUNS / "journal" / "least_period" / app
    shutil.rmtree(out, ignore_errors=True)         # of an interrupted run
    least = J.bounds()[app]["least_period"]
    r = run(J.problem(app), Settings(evaluations=LEAST_EVALUATIONS, seed=LEAST_SEED, workers=8,
                                     objectives=("period", "cores"), always_firing=True), out=out)
    best = min(r.front, key=lambda m: m.objectives)
    figures = json.loads((out / "front" / f"{best.rank}.check.json").read_text())["figures"]
    exact = next(iter(figures["period"].values()))["exact"]
    return {"least_period": least, "period_exact": exact, "reached": exact == str(least),
            "evaluation": best.evaluation, "evaluations": r.evaluations,
            "cores": len(best.design.used_slots()), "total_cost": best.figures.costs.total,
            "check_ok": best.check_ok}


def least_period() -> int:
    table = Table(paths.JOURNAL_RESULTS / "least_period.csv", ["application"], LEAST_FIELDS)
    return run_all(table, ({"application": a} for a in ("rasta", "sobel", "jpeg")), _run_least)


EXPERIMENTS = {
    "least_period": ("journal inputs: a design with the least always-firing period per "
                     "application (minutes, alone)", least_period),
    "journal_pilot": ("journal: what an evaluation costs, one short run per instance and arm "
                      "(more than an hour, detached, alone)", _lazy("journal_pilot", "pilot")),
}
