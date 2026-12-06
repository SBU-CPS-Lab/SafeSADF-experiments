"""The case study's losses that leave an application scenario without output.

In the UAV case study (C4, `conf_case.py`) the output of `uav` in `lo` is
Shar, the only sink of `g_lo`, and in `hi` the output role of Stab's pattern
(voter or selector, on the io card). Log and Shar have the loss reaction
`drop`. When the card that holds them is lost, the post-fault scenario of
`lo` has no output, while that of `hi` has one; SafeSADF's takeover latency
of an application with scenarios is the alternation of its scenarios
(SafeSADF/docs/design.md, Applications with scenarios), so it reports a
figure taken from `hi` alone. While the application stays in `lo`, no
correct output comes after the loss: the figure bounds nothing.

The rule of this experiment (PARAMETERS.md, C4): such a loss has no latency
bound and counts as late at every process safety time; a detected loss of
the unit then leads to `unsafe` in the risk chain. The reported figure is
kept as information.

Rows.

- `c4_dropped.csv`, one row per design of `c4_designs.csv` (same key):
  the units on whose loss some post-fault combined scenario of an
  application has an output firing and another has none (`dropped`, from
  SafeSADF's health and group models, the test that its latency query
  makes), the same units from a rule on the inputs alone (`dropped_rule`:
  Shar, with Log, on a channel card; Stab's output role on the io card), the
  reported latency of each, and the late units of `uav` at every PST level
  with the existing reading (exact latency above the level) and under the
  rule.
- `c4_dropped_risk.csv`, one row per design and PST level whose late units
  the rule changes: the risk figure with those late units, from SafeSADF's
  evaluator (`evaluate.risk.risk_chain`) and from its independent checker,
  which checks the design in a process of its own (`checkworker.py`) and
  computes the figure with the late units added (field `late`). The problem
  has no PST: the late units are given, not derived from a PST, since for
  some designs no single PST makes exactly these units late.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Iterator, Mapping
from fractions import Fraction
from pathlib import Path

import conf_case as C
import paths
from designs import problem_of
from harness import Table, checker, run_all

WORKERS = C.WORKERS
RUNS = paths.RUNS / "conf" / "c4_dropped"
LEVELS = tuple(str(x) for x in C.PST_LEVELS)     # "100", "75", "50"
APP = "uav"                                      # the application with a PST
SINK, CHAIN_HEAD = "uav.Shar", "uav.Log"         # g_lo's only sink and its producer

DROP_FIELDS = ["dropped", "dropped_scenarios", "silent", "dropped_rule", "views_agree",
               "latency_dropped", "latency_defined", "late_existing", "late_rule",
               "changed_levels", "validated_by", "detect_s"]
RISK_FIELDS = ["late", "pfh", "pfh_apps", "unsafe", "safe", "pfh_checker", "pfh_apps_checker",
               "late_added", "check_ok", "check_failed", "check_records", "risk_s", "check_s"]


# ---------------------------------------------------------------------------
# Which losses leave a scenario without output
# ---------------------------------------------------------------------------
def outputs_after_loss(problem, sup, design) -> dict[str, dict[str, dict[str, bool]]]:
    """Per application and fault unit after whose loss it runs: whether each
    post-fault combined scenario of its group has an output firing. The
    test is that of SafeSADF's latency query
    (`safesadf.evaluate.timing.latency_queries`): output nodes of the
    application in the scenario, their firing copies, present in the
    scenario of the group model."""
    from safesadf.evaluate.bag import qualify
    from safesadf.evaluate.timing import checked_health, mode_models
    from safesadf.patterns.modes import POST
    health = checked_health(problem, design, sup)
    out: dict[str, dict[str, dict[str, bool]]] = {}
    for g in mode_models(problem, design, sup):
        model = g.model
        present = [s.name for s in model.scenarios]
        for k, app in enumerate(g.applications):
            def local(copy: str, k: int = k, n: int = len(g.applications)) -> str:
                name = copy.rpartition(".")[2]
                return name if n == 1 else qualify(k, name)
            outputs = {s: [local(c) for o in health.output_nodes(app, s)
                           for c in health.node_copies(o, s)] for s in present}
            if not any(outputs.values()):
                continue
            for u in health.units:
                mode = f"{POST}_{u.name}"
                post = [s.name for s in health.in_mode(mode) if s.name in outputs]
                if not post or health.service(mode, app) is None:
                    continue
                out.setdefault(app, {})[u.name] = {
                    s: any(o in model.scenario(s).exec_time for o in outputs[s]) for s in post}
    return out


def dropped_by_rule(binding: str, kind_stab: str) -> dict[str, list[str]]:
    """The dropped-output losses from the inputs alone: `g_lo`'s only sink
    Shar (loss reaction `drop`, fed by Log, which is `drop` too and on the
    same card in every C4 binding) on channel card c makes the loss of c
    leave `lo` without output; `hi`'s output, the output role of Stab's
    pattern, is on the io card in every C4 binding, so `hi` keeps one. Shar
    on the io card: the loss of that card stops `uav` (Nav, `fail_safe`)."""
    base = C.parse_base(binding)
    slot = {n: s for s, order in base.items() for n in order}
    if slot[SINK] != slot[CHAIN_HEAD]:
        raise AssertionError(f"{binding}: Log and Shar on different cards")
    if slot[C.monitor("Stab", kind_stab)] != 0:
        raise AssertionError(f"{binding}: Stab's output role off the io card")
    return {APP: [f"f{slot[SINK]}"]} if slot[SINK] != 0 else {}


def late_sets(latency: Mapping[str, Fraction], dropped: list[str]
              ) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The late units of `uav` at every PST level: existing (exact latency
    above the level) and under the rule (also every dropped unit)."""
    existing = {lv: sorted(u for u, x in latency.items() if x > int(lv)) for lv in LEVELS}
    rule = {lv: sorted(set(existing[lv]) | set(dropped)) for lv in LEVELS}
    return existing, rule


def _kinds(task: Mapping[str, str]) -> tuple[str, str]:
    return C.KIND[task["pattern_avoid"]], C.KIND[task["pattern_stab"]]


def _design(task: Mapping[str, str]):
    ka, ks = _kinds(task)
    return C.build(C.problem(), ka, task["variant_avoid"], ks, task["variant_stab"],
                   C.parse_base(task["binding"]))


def _run_detect(task) -> dict:
    t0 = time.perf_counter()
    p, sup = problem_of(str(C.problem()))
    fires = outputs_after_loss(p, sup, _design(task))
    dropped = {a: sorted(u for u, f in per.items() if any(f.values()) and not all(f.values()))
               for a, per in fires.items()}
    dropped = {a: us for a, us in dropped.items() if us}
    scen = {a: {u: sorted(s for s, f in fires[a][u].items() if not f) for u in us}
            for a, us in dropped.items()}
    silent = {a: sorted(u for u, f in per.items() if not any(f.values()))
              for a, per in fires.items()}
    silent = {a: us for a, us in silent.items() if us}
    rule = dropped_by_rule(task["binding"], _kinds(task)[1])
    lat = {a: {u: Fraction(x) for u, x in per.items()}
           for a, per in json.loads(task["latency_exact"]).items()}
    lat_dropped = {a: {u: str(lat.get(a, {})[u]) for u in us if u in lat.get(a, {})}
                   for a, us in dropped.items()}
    defined = all(u in lat.get(a, {}) for a, us in dropped.items() for u in us)
    existing, ruled = late_sets(lat.get(APP, {}), dropped.get(APP, []))
    return {"dropped": dropped, "dropped_scenarios": scen, "silent": silent,
            "dropped_rule": rule, "views_agree": dropped == rule,
            "latency_dropped": lat_dropped, "latency_defined": defined,
            "late_existing": existing, "late_rule": ruled,
            "changed_levels": [lv for lv in LEVELS if existing[lv] != ruled[lv]],
            "validated_by": "structure", "detect_s": round(time.perf_counter() - t0, 4)}


# ---------------------------------------------------------------------------
# The risk figure with given late units
# ---------------------------------------------------------------------------
def evaluator_risk(problem, sup, design, late: Mapping[str, list[str]]) -> dict:
    """SafeSADF's evaluator chain of every application with the late units
    given (`safesadf.evaluate.risk.risk_chain`), as `evaluate.risk.risk`
    computes it from the latencies and the PST."""
    from safesadf.evaluate.risk import SAFE, UNSAFE, risk_chain, unit_rates
    from safesadf.evaluate.timing import checked_health
    health = checked_health(problem, design, sup)
    rates = unit_rates(problem, health)
    params = problem.safety.risk
    apps = {}
    for g in problem.applications:
        chain = risk_chain(problem, health, g.name, rates, frozenset(late.get(g.name, ())),
                           params)
        dist = chain.distribution(params.mission_time)
        apps[g.name] = {"pfh": dist[UNSAFE] / params.mission_time, "unsafe": dist[UNSAFE],
                        "safe": dist[SAFE]}
    return {"pfh": sum(a["pfh"] for a in apps.values()), "apps": apps}


def _work() -> Path:
    return paths.TMP / "work" / f"c4_dropped_{os.getpid()}"


def _run_risk(task) -> dict:
    prob = C.problem()
    p, sup = problem_of(str(prob))
    design = _design(task)
    late = {APP: json.loads(task["late"])}
    t0 = time.perf_counter()
    ev = evaluator_risk(p, sup, design, late)
    risk_s = round(time.perf_counter() - t0, 4)
    work = _work()
    work.mkdir(parents=True, exist_ok=True)
    d_path = work / "design.json"
    design.save(d_path)
    v = checker().check(prob, d_path, None, work / "check.json", late=late)
    fig = v.get("figures", {}).get("risk", {})
    if not v.get("ok"):
        keep = RUNS / "failed" / f"{task['pst_level']}_{task['variant_avoid']}_" \
            f"{task['variant_stab']}_{task['binding']}".replace("|", "__").replace(",", "-")
        shutil.copytree(work, keep, dirs_exist_ok=True)
    return {"late": late[APP], "pfh": ev["pfh"],
            "pfh_apps": {a: x["pfh"] for a, x in ev["apps"].items()},
            "unsafe": {a: x["unsafe"] for a, x in ev["apps"].items()},
            "safe": {a: x["safe"] for a, x in ev["apps"].items()},
            "pfh_checker": fig.get("pfh", ""),
            "pfh_apps_checker": {a: x["pfh"] for a, x in fig.get("applications", {}).items()},
            "late_added": v.get("late_added", {}), "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
            "check_records": v.get("records", 0), "risk_s": risk_s,
            "check_s": v.get("seconds", "")}


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------
def _designs() -> list[dict[str, str]]:
    rows = Table(paths.CONF_RESULTS / "c4_designs.csv", C.DESIGN_KEY, C.DESIGN_FIELDS).rows()
    return [r for r in rows if r["status"] == "design"]


def detect_tasks(designs: list[dict[str, str]]) -> Iterator[dict]:
    for r in designs:
        if r["check_ok"] != "True":
            raise SystemExit(f"c4_dropped: a C4 design fails the checker: {r['binding']}")
        yield {**{k: r[k] for k in C.DESIGN_KEY}, "latency_exact": r["latency_exact"]}


def c4_dropped() -> int:
    """Every C4 design: the losses that leave a scenario without output; then
    the risk figure under the rule where its late units change."""
    designs = _designs()
    if not designs:
        raise SystemExit("c4_dropped: results/conf/c4_designs.csv has no designs; run c4")
    C.problem()                     # written once, before the worker processes read it
    dtable = Table(paths.CONF_RESULTS / "c4_dropped.csv", C.DESIGN_KEY, DROP_FIELDS)
    n = run_all(dtable, detect_tasks(designs), _run_detect, workers=WORKERS, quiet=True)
    rows = dtable.rows()
    bad = [r["binding"] for r in rows if r["views_agree"] != "True" or
           r["latency_defined"] != "True"]
    if bad:
        raise SystemExit(f"c4_dropped: {len(bad)} designs where the two views of the dropped "
                         f"output disagree or a dropped unit has no latency, e.g. {bad[:3]}")
    tasks = [{**{k: r[k] for k in C.DESIGN_KEY}, "pst_level": lv,
              "late": json.dumps(json.loads(r["late_rule"])[lv])}
             for r in rows for lv in json.loads(r["changed_levels"])]
    rtable = Table(paths.CONF_RESULTS / "c4_dropped_risk.csv", C.DESIGN_KEY + ["pst_level"],
                   RISK_FIELDS)
    n += run_all(rtable, tasks, _run_risk, workers=WORKERS, quiet=True)
    return n
