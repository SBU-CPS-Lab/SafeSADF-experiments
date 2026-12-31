"""Pilot of the journal experiments: what an evaluation costs.

One short search per instance and arm, from which the budgets of the long
searches are fixed. Its figures are no results of the paper: the runs are far
too short for that, no macro is made from them, and their seed (901) is used
by no experiment. `results/journal/pilot.csv` has one row per configuration;
a configuration that several experiments share runs once.

Method. The runs go one after the other, each with 8 evaluation processes and
nothing else on the machine, because the wall-clock time is what is measured.
The time of every generation is taken around the batch that SafeSADF
evaluates; the cost of the first and of the last quarter of a run shows
whether evaluations get cheaper while the search converges. Two
configurations run again with a larger budget (`long`) for the same reason.
`sample` configurations are one population of random genomes. A run that ends
with an error, for example an analysis of SDF3 over its time limit, is a row
with that error.

`pilot_cpsat.csv`: SafeDSE's exact model (MiniZinc, CP-SAT with 4 threads)
on one of its instances and on a generated graph, under a short time limit.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

import journal_problems as J
import paths
from harness import Table, run_all

SEED = 901
WORKERS = 8
FAR = 10 ** 7           # a process safety time that binds nothing: the latency is computed
FIELDS = ["experiments", "settings", "genes", "evaluations", "designs", "wall_seconds",
          "seconds_per_evaluation", "first_quarter", "last_quarter", "feasible_share",
          "feasible_last_quarter", "sdf3_share", "analysis_calls", "cache_hits", "front",
          "best_total_cost", "check_seconds", "check_ok", "error"]


def _modal(app: str, loss: str = "drop", bound: str | None = "1.25",
           pst: str | float | None = "2.0") -> Callable[[], Path]:
    def build() -> Path:
        b = J.bounds()[app]
        key = "1.00" if app == J.CASE and bound else bound
        limit = b["bounds"][key] if key else None
        late = b["process_safety_time"][key][pst] if isinstance(pst, str) else pst
        return J.problem(app, loss, limit, late)
    return build


def configurations() -> dict[str, tuple[str, Callable[[], Path], dict]]:
    """Name -> (experiments that use it, problem, settings)."""
    out: dict[str, tuple[str, Callable[[], Path], dict]] = {}

    def add(name: str, used: str, build: Callable[[], Path], evaluations: int, **s) -> None:
        out[name] = (used, build, {"evaluations": evaluations, **s})

    tool = paths.SAFESADF / "data"
    # static instances: J1, and the other arms of J4 and J7
    for n in J.STATIC:
        used = "J1" + (" J4" if n == "f_both3" else "") + \
            (" J7" if n in ("f_both3", "f_random_hw", "v_nvp") else "")
        add(f"static_{n}", used, lambda n=n: J.static(n), 3000)
    for n in ("duplex", "static"):
        add(f"tiny_{n}", "J1", lambda n=n: tool / "tiny" / f"{n}.yaml", 1000)
    for n in ("f_both3", "f_random_hw", "v_nvp"):
        for join, symmetry in ((0.5, "card_type"), (0.0, "none"), (0.0, "card_type")):
            add(f"static_{n}_join{join}_{symmetry}", "J7", lambda n=n: J.static(n), 3000,
                join=join, symmetry=symmetry)
    # J2: generated graphs and SDF3's models with application scenarios
    for n in (16, 32, 64, 128):
        add(f"generated_{n}_static", "J2 J4" if n == 32 else "J2",
            lambda n=n: J.generated(n, 1), {16: 3000, 32: 3000, 64: 1500, 128: 1000}[n])
    for n, k in ((16, 100), (32, 50), (64, 8), (128, 8)):
        add(f"generated_{n}_library", "J2", lambda n=n: J.generated(n, 1, "modes"), k,
            pop_size=min(k, 50))
    for n in J.SDF3_MODELS:
        add(f"sdf3_{n}", "J2", lambda n=n: J.sdf3_model(n), 50 if n == "mp3decoder" else 500)
    # J3 and J6: the library on the applications
    for app in J.APPLICATIONS:
        k = 1000 if app == J.CASE else 300
        add(f"{app}_a", "J3" + (" J6" if app != "jpeg" else "") + (" J4" if app == "rasta" else ""),
            _modal(app), k)
        add(f"{app}_b", "J3", _modal(app), k, always_firing=True)
        add(f"{app}_c", "J3", _modal(app, "recover"), k)
        add(f"{app}_a_nopst", "J3" + (" J6" if app != "jpeg" else ""), _modal(app, pst=None), k)
    for bound in ("1.00", "1.50"):
        add(f"rasta_a_bound{bound}", "J3", _modal("rasta", bound=bound), 300)
    for app in ("rasta", "sobel", J.CASE):
        add(f"{app}_sample", "J6", _modal(app, bound=None, pst=FAR), 200, pop_size=200)
    # J4: the other constraint handlings and algorithms
    for name, build, k in (("static_f_both3", lambda: J.static("f_both3"), 3000),
                           ("generated_32_static", lambda: J.generated(32, 1), 3000),
                           ("rasta_a", _modal("rasta"), 300)):
        for handling in ("decoder", "repair", "penalty"):
            for algorithm in ("nsga2", "nsga3", "sms-emoa"):
                if (handling, algorithm) != ("decoder", "nsga2"):
                    add(f"{name}_{handling}_{algorithm}", "J4", build, k,
                        constraint_handling=handling, algorithm=algorithm)
    add("case_study_pfh", "J5", _modal(J.CASE), 1000,
        objectives=("total_cost", "period", "pfh"))
    # whether the cost falls while the search converges
    add("rasta_a_long", "J3 J4 J6", _modal("rasta"), 4000)
    add("rasta_c_long", "J3", _modal("rasta", "recover"), 2000)
    # how many evaluations the hardest cases need until a design is feasible
    add("sobel_c_long", "J3", _modal("sobel", "recover"), 3000)
    add("rasta_a_bound1.00_long", "J3", _modal("rasta", bound="1.00"), 3000)
    add("jpeg_c_long", "J3", _modal("jpeg", "recover"), 2000)
    add("rasta_c_longer", "J3", _modal("rasta", "recover"), 5000)
    return out


def _run(task: Mapping[str, object]) -> dict:
    from safesadf.search import Settings, run
    from safesadf.search import problem as search_problem
    used, build, settings = configurations()[task["configuration"]]
    out = paths.RUNS / "journal" / "pilot" / task["configuration"]
    shutil.rmtree(out, ignore_errors=True)          # of an interrupted run
    row = {"experiments": used, "settings": settings}
    batches: list[tuple[int, float]] = []           # genomes and seconds per generation
    evaluate = search_problem.SearchProblem._evaluate

    def timed(self, X, *a, **k):
        t = time.perf_counter()
        evaluate(self, X, *a, **k)
        batches.append((len(X), time.perf_counter() - t))

    search_problem.SearchProblem._evaluate = timed
    start = time.perf_counter()
    try:
        r = run(build(), Settings(seed=SEED, workers=WORKERS, **settings), out=out)
    except Exception as e:                          # noqa: BLE001 - the error is the finding
        text = f"{type(e).__name__}: {e}".replace(str(paths.ROOT), "<repository>")
        return {**row, "evaluations": sum(n for n, _ in batches),
                "wall_seconds": round(time.perf_counter() - start, 2), "error": text[:400]}
    finally:
        search_problem.SearchProblem._evaluate = evaluate
    quarter = max(1, len(batches) // 4)

    def cost(part) -> float:
        return round(sum(t for _, t in part) / sum(n for n, _ in part), 5)

    with (out / "evaluations.csv").open(newline="") as f:
        feasible = [x["feasible"] == "1" for x in csv.DictReader(f)]
    tail = feasible[-max(1, len(feasible) // 4):]
    p = r.profile
    return {**row, "genes": json.loads((out / "run.json").read_text())["genes"],
            "evaluations": r.evaluations, "designs": r.analysed,
            "wall_seconds": round(r.seconds, 2),
            "seconds_per_evaluation": round(r.seconds / r.evaluations, 5),
            "first_quarter": cost(batches[:quarter]), "last_quarter": cost(batches[-quarter:]),
            "feasible_share": round(sum(feasible) / len(feasible), 4),
            "feasible_last_quarter": round(sum(tail) / len(tail), 4),
            "sdf3_share": round(p.tool_seconds / (p.decode_seconds + p.evaluation_seconds), 3),
            "analysis_calls": p.analysis_calls, "cache_hits": p.analysis_cache_hits,
            "front": len(r.front),
            "best_total_cost": r.best("total_cost") if r.front else "",
            "check_seconds": round(r.check_seconds, 2),
            "check_ok": r.checked if r.front else ""}


CPSAT_FIELDS = ["experiments", "status", "objective", "wall_seconds"]
CPSAT = {   # instance -> (experiments, metric, bounds, time limit in s)
    "f_both3": ("J1", "TOTALCOST", {}, 120),
    "f_both3_period_600": ("J1", "TOTALCOST", {"THROUGHPUT": 600}, 120),
    "generated_16": ("J2", "TOTALCOST", {}, 60),
}


def _dzn(instance: str) -> Path:
    if not instance.startswith("generated"):
        return paths.SAFEDSE / "out" / "f_both3.dzn"
    where = J.generated(16, 1).parent
    out = paths.ROOT / "build" / "journal" / f"{instance}.dzn"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(paths.SAFEDSE / "tools" / "build_dzn.py"),
                    "--app", str(where / "app.sdf.xml"), "--platform", str(where / "platform.xml"),
                    "--wcets", str(where / "WCETs.xml"), "--constraints", str(where / "desConst.xml"),
                    "--safety", str(where / "safety.xml"), "--cost-model",
                    str(where / "cost_model.xml"), "--patterns", str(where / "patterns.yaml"),
                    "-o", str(out)], check=True, capture_output=True,
                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return out


def _run_cpsat(task: Mapping[str, object]) -> dict:
    used, metric, bounds, limit = CPSAT[task["instance"]]
    code = ("import json,sys; sys.path.insert(0, sys.argv[1]); import solve; "
            "r = solve.run(sys.argv[2], sys.argv[3], json.loads(sys.argv[4]), threads=4, "
            "time_limit_ms=1000*int(sys.argv[5]), timeout=60+int(sys.argv[5])); "
            "print(json.dumps({k: r.get(k) for k in ('status', 'objective', 'seconds')}))")
    p = subprocess.run([sys.executable, "-c", code, str(paths.SAFEDSE / "tools"),
                        str(_dzn(task["instance"])), metric, json.dumps(bounds), str(limit)],
                       capture_output=True, text=True, check=True,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    r = json.loads(p.stdout.splitlines()[-1])
    return {"experiments": used, "status": r["status"], "objective": r["objective"],
            "wall_seconds": round(r["seconds"], 2)}


def pilot() -> int:
    table = Table(paths.JOURNAL_RESULTS / "pilot.csv", ["configuration"], FIELDS)
    n = run_all(table, ({"configuration": c} for c in configurations()), _run)
    cpsat = Table(paths.JOURNAL_RESULTS / "pilot_cpsat.csv", ["instance"], CPSAT_FIELDS)
    return n + run_all(cpsat, ({"instance": i} for i in CPSAT), _run_cpsat)
