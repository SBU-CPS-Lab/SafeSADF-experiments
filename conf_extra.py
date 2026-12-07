"""Further checks of the conference results that need a run.

- `risk_split`: the PFH of the unprotected chain (the library's `none`, SIL 1)
  at the reference point of C2, in the layouts `own` and `io`, and the PFH of
  two designs split by where the dangerous failures leave the chain: the cold
  duplex (layout `io`, spare core in mode `default`) and the unprotected
  chain.
- `peak_memory`: the peak memory of the analysis and of the check of the largest
  models of C6, each in a process of its own under `/usr/bin/time -v`.
- `wcet_sweep`: the cold duplex against the hot one on the chain with two
  protected actors (C1b's bindings) over random WCET tables.

The reference point is C2's: coverage 0.9, beta 0.02, beta_D 0.01, rate 5e-6
per hour for every card, mission 87,600 h, proof tests every 8,760 h, MTTR 8 h
(PARAMETERS.md). Every design row carries the verdict of the independent
checker; a row of the split carries `validated_by`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Collection, Iterator
from pathlib import Path

import paths
import problems as P
from conf_library import (CHANNEL_CARDS, MISSION, MTTR, PERIOD_BOUND, PROOF_TEST, RUNS, _build,
                          _design_spec, _problem, analyse_and_check, io_layout, own_layout,
                          timing_columns)
from designs import active, build, canonical, problem_of, topological_base
from harness import Table, run_all

REF = {"coverage": 0.9, "beta": 0.02, "lambda_d": 5e-6}
REF_RISK = {"coverage": REF["coverage"], "beta": REF["beta"], "beta_detected": REF["beta"] / 2,
            "mission_time": MISSION, "repair_time": MTTR, "proof_test_interval": PROOF_TEST}
NONE_SIL = 1                  # SIL that `none` provides (SafeSADF/docs/patterns.md): 0 or 1


# ---------------------------------------------------------------------------
# The unprotected chain and the split of the PFH
# ---------------------------------------------------------------------------
def none_problem(tag: str = "extra") -> Path:
    """C2's chain problem with P left unprotected: it claims SIL 1, what
    `none` provides, the platform, rates and risk parameters as C2's."""
    return P.write_problem(f"lib_none/{tag}", [P.DATA / "library" / "chain.sdf.xml"],
                           P.CONF_INPUTS / "library_WCETs.xml",
                           P.platform_xml(1, CHANNEL_CARDS, REF["lambda_d"], REF["lambda_d"]),
                           P.safety_xml({"P": NONE_SIL}, "random_hw", REF_RISK),
                           P.constraints_xml("chain", PERIOD_BOUND, None), problem_name="chain")


def _none_design(prob: Path, layout: str):
    act = active(prob, "chain", {"Src": "none", "P": "none", "K": "none"})
    base = topological_base(act, (own_layout if layout == "own" else io_layout)(act))
    design = build(prob, act, {"Src": ("none", "default"), "P": ("none", "default"),
                               "K": ("none", "default")}, base)
    return design, canonical(base)


def _cold_spec(layout: str) -> dict:
    prob = _problem({"kind": "lib", "pattern": "duplex_standby"})
    act = active(prob, "chain", {"Src": "none", "P": "duplex_standby", "K": "none"})
    return _design_spec("lib", "duplex_standby", {"P": "cold"}, layout,
                        topological_base(act, (own_layout if layout == "own" else io_layout)(act)))


def split_pfh(problem: Path, analysis, app: str = "chain",
              late: Collection[str] | None = None) -> list[dict]:
    """The PFH of an application split by the state a dangerous failure
    leaves from. A failure out of `nominal` is split further by cause: the
    undetected failure of a unit that drives the output, a detected loss
    whose takeover is late, a common-cause failure. The causes are recomputed
    here from the tool's public functions and must add up to the chain's
    own rate out of `nominal`; the states other than `nominal` hold the
    second failures. The probabilities come from the chain itself, whose
    transitions into `unsafe` are redirected to one absorbing state per
    source. With `late` given, the chain is built with exactly those late
    units instead of those the analysis derived from the process safety
    time."""
    from safesadf.design import split_node
    from safesadf.evaluate.risk import (UNSAFE, Chain, ccf_groups, drives_output, risk_chain,
                                        unit_rates)
    from safesadf.patterns.modes import NOMINAL
    p, _ = problem_of(str(problem))
    t = analysis.timing
    health = t.health
    params = p.safety.risk
    rates = unit_rates(p, health)
    from_analysis = late is None
    if from_analysis:
        chain = analysis.risk.applications[app].chain
        late = set(t.late(app))
    else:
        late = set(late)
        chain = risk_chain(p, health, app, rates, frozenset(late), params)
    mine = {n for n in health.roles if split_node(n)[0] == app}
    nominal = health.mode_firing(NOMINAL, app)
    groups = ccf_groups(p, health)
    grouped = set().union(*groups) if groups else set()
    c, beta = params.coverage, params.beta
    terms: list[tuple[str, str, float]] = []
    for u in health.units:
        if rates[u.name] == 0:
            continue
        if u.name in late:
            terms.append(("late_takeover", u.name, c * rates[u.name] * (
                (1 - params.beta_detected) if u.name in grouped else 1)))
        hit = u.members & mine
        if hit and any(drives_output(p, health, n) for n in hit & nominal):
            terms.append(("undetected_failure", u.name, (1 - c) * rates[u.name] * (
                (1 - beta) if u.name in grouped else 1)))
    for g in groups:
        if any(u.members & nominal for u in health.units if u.name in g):
            terms.append(("common_cause", "+".join(sorted(g)),
                          beta * (1 - c) * max(rates[x] for x in g)))
    total = chain.rates.get((NOMINAL, UNSAFE), 0.0)
    if abs(sum(r for *_, r in terms) - total) > 1e-12 * max(total, 1e-300):
        raise ValueError(f"{problem}: the causes out of nominal ({sum(r for *_, r in terms)}) "
                         f"differ from the chain's rate {total}")
    sources = sorted({a for (a, b) in chain.rates if b == UNSAFE})
    split = {(a, f"{UNSAFE}@{a}" if b == UNSAFE else b): r for (a, b), r in chain.rates.items()}
    states = chain.states + tuple(f"{UNSAFE}@{a}" for a in sources)
    dist = Chain(states, split, chain.initial, chain.tests, chain.test_interval).distribution(
        params.mission_time)
    whole = (analysis.risk.applications[app].unsafe if from_analysis
             else chain.distribution(params.mission_time)[UNSAFE])
    got = sum(dist[f"{UNSAFE}@{a}"] for a in sources)
    if abs(got - whole) > 1e-9 * whole:
        raise ValueError(f"{problem}: the parts ({got}) differ from the chain's {whole}")
    out = []
    for a in sources:
        pfh = dist[f"{UNSAFE}@{a}"] / params.mission_time
        if a == NOMINAL:
            for kind, unit, r in terms:
                out.append({"source": a, "kind": kind, "unit": unit, "rate": r,
                            "pfh_part": pfh * r / total})
        else:
            out.append({"source": a, "kind": "second_failure", "unit": "",
                        "rate": chain.rates[(a, UNSAFE)], "pfh_part": pfh})
    return out


# ---------------------------------------------------------------------------
# risk_split
# ---------------------------------------------------------------------------
BASE_FIELDS = ["cards", "latency_exact", "pfh", "unsafe", "safe", "pfh_checker", "check_ok",
               "check_failed", "analysis_s", "check_s"]
PARTS_FIELDS = ["rate", "pfh_part", "pfh_total", "pfh_checker", "check_ok", "validated_by"]
PART_DESIGNS = (("none:io", "default"), ("lib:duplex_standby:P=cold:io", "default"))


def _risk_run(design_id: str, spare_mode: str):
    """Analysis and check of one design of the split, at the reference point
    and without a PST."""
    where = RUNS / "extra" / f"{design_id}_{spare_mode}".replace(":", "_").replace("=", "")
    if design_id.startswith("none:"):
        prob = none_problem()
        design, _ = _none_design(prob, design_id.split(":")[1])
    else:
        spec = _cold_spec(design_id.rsplit(":", 1)[1])
        prob = _problem(spec, rate=REF["lambda_d"], risk=REF_RISK, pst=None, tag="extra")
        design, _ = _build(spec, spare_mode, prob)
    return prob, analyse_and_check(prob, design, where, with_risk=True)


def _run_base(task) -> dict:
    layout = task["layout"]
    prob = none_problem()
    design, base = _none_design(prob, layout)
    res = analyse_and_check(prob, design, RUNS / "extra" / f"none_{layout}", with_risk=True)
    cols = timing_columns(res, "chain")
    a, v = res["analysis"], res["verdict"]
    x = a.risk.applications["chain"]
    return {"cards": cols["cards"], "latency_exact": cols["latency_exact"], "pfh": a.risk.pfh,
            "unsafe": x.unsafe, "safe": x.safe,
            "pfh_checker": v.get("figures", {}).get("risk", {}).get("pfh", ""),
            "check_ok": cols["check_ok"], "check_failed": cols["check_failed"],
            "analysis_s": res["analysis_s"], "check_s": cols["check_s"]}


def _run_parts(task) -> dict:
    prob, res = _risk_run(task["design_id"], task["spare_mode"])
    a, v = res["analysis"], res["verdict"]
    rows = split_pfh(prob, a)
    key = (task["source"], task["kind"], task["unit"])
    row = next(r for r in rows if (r["source"], r["kind"], r["unit"]) == key)
    chk = v.get("figures", {}).get("risk", {}).get("pfh", "")
    ok = bool(v.get("ok")) and chk != "" and abs(sum(r["pfh_part"] for r in rows) - chk) <= \
        1e-9 * chk
    return {"rate": row["rate"], "pfh_part": row["pfh_part"], "pfh_total": a.risk.pfh,
            "pfh_checker": chk, "check_ok": bool(v.get("ok")),
            "validated_by": "sum_equals_checker" if ok else "FAILED"}


def _parts_tasks() -> Iterator[dict]:
    for design_id, spare_mode in PART_DESIGNS:
        prob, res = _risk_run(design_id, spare_mode)
        for r in split_pfh(prob, res["analysis"]):
            yield {"design_id": design_id, "spare_mode": spare_mode, "source": r["source"],
                   "kind": r["kind"], "unit": r["unit"]}


def risk_split() -> int:
    base = Table(paths.CONF_RESULTS / "risk_baseline.csv", ["pattern", "layout"], BASE_FIELDS)
    n = run_all(base, ({"pattern": "none", "layout": l} for l in ("own", "io")), _run_base)
    parts = Table(paths.CONF_RESULTS / "risk_split.csv",
                  ["design_id", "spare_mode", "source", "kind", "unit"], PARTS_FIELDS)
    return n + run_all(parts, _parts_tasks(), _run_parts)


# ---------------------------------------------------------------------------
# peak_memory: peak memory of C6's largest models
# ---------------------------------------------------------------------------
MEM_TASKS = ({"model": "chain", "pattern": "tmr_two_of_three", "layout": "own", "k": 32},
             {"model": "mp3decoder", "pattern": "duplex_standby", "layout": "io", "k": 1},
             {"model": "case_study", "pattern": "reference", "layout": "reference", "k": 2})
MEM_FIELDS = ["nodes", "scenarios", "analysis_s", "check_s", "pfh", "pfh_checker", "check_ok",
              "check_failed", "rss_tree_kb", "rss_self_kb", "rss_children_kb", "cpus"]


def _mem_child(task_json: str) -> int:
    """One C6 row in this process; prints its figures and the peak sizes."""
    import resource

    from conf_scaling import _run_c6
    from harness import checker
    row = _run_c6(json.loads(task_json))
    client = checker()
    if client.proc is not None:                      # reap the checker's process: it counts
        client.proc.stdin.close()
        client.proc.wait()
    row["rss_self_kb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    row["rss_children_kb"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print("ROW " + json.dumps(row, default=str), flush=True)
    return 0


def _run_mem(task) -> dict:
    log = paths.TMP / "peak_memory_time.txt"
    cmd = ["/usr/bin/time", "-v", "-o", str(log), sys.executable, str(paths.ROOT / "conf_extra.py"),
           "--mem-child", json.dumps({k: task[k] for k in ("model", "pattern", "layout", "k")})]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=paths.ROOT)
    line = next((x for x in proc.stdout.splitlines() if x.startswith("ROW ")), None)
    if line is None:
        raise RuntimeError(f"memory run failed: {proc.stderr[-2000:]}")
    row = json.loads(line[len("ROW "):])
    tree = next(int(x.split(":")[1]) for x in log.read_text().splitlines()
                if "Maximum resident set size" in x)
    row["rss_tree_kb"] = tree
    row["cpus"] = os.cpu_count()
    return {k: row[k] for k in MEM_FIELDS}


def peak_memory() -> int:
    table = Table(paths.CONF_RESULTS / "peak_memory.csv", ["model", "pattern", "layout", "k"],
                  MEM_FIELDS)
    return run_all(table, MEM_TASKS, _run_mem)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--mem-child":
        raise SystemExit(_mem_child(sys.argv[2]))
    raise SystemExit("run it through harness.py: python harness.py risk_split peak_memory")


# ---------------------------------------------------------------------------
# wcet_sweep: cold against hot over random WCET tables
# ---------------------------------------------------------------------------
WCET_SEEDS = tuple(range(3001, 3009))       # disjoint from the tool's and the journal's seeds
WCET_SPREAD = 0.5                           # every time drawn within +-50 % of the base value
WCET_PATTERNS = ("duplex_standby", "degraded_fallback")
WCET_VARIANTS = ("hot", "cold")
WCET_FIELDS = ["status", "nominal_period_exact", "latency_max_exact", "cards", "cost_total",
               "check_ok", "check_failed", "spare_shares_owner", "spare_shares_other",
               "analysis_s", "check_s"]


def wcet_table(seed: int) -> Path:
    """The WCET table of `inputs/conf/chain2_WCETs.xml` with every task
    type's time of mode `default` multiplied by a factor drawn uniformly from
    [1 - WCET_SPREAD, 1 + WCET_SPREAD] and rounded to a whole number of at
    least 1; mode `slow` keeps twice that time. Every task type has its own
    draw (one per file entry, in file order, from `random.Random(seed)`), so
    the copies of a task share its time."""
    import random
    import xml.etree.ElementTree as ET
    rng = random.Random(seed)
    tree = ET.parse(P.CONF_INPUTS / "chain2_WCETs.xml")
    for m in tree.getroot().findall("mapping"):
        f = rng.uniform(1 - WCET_SPREAD, 1 + WCET_SPREAD)
        cells = {w.get("mode"): w for w in m.findall("wcet")}
        base = int(cells["default"].get("wcet"))
        value = max(1, round(base * f))
        cells["default"].set("wcet", str(value))
        cells["slow"].set("wcet", str(2 * value))
    out = P.PROBLEMS / "_wcets"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"wcet_sweep_{seed}.xml"
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f"<!-- Written by conf_extra.py: chain2_WCETs.xml with every task time of mode default "
            f"drawn within +-{WCET_SPREAD:.0%} of its value, seed {seed}; mode slow twice. -->\n"
            + ET.tostring(tree.getroot(), encoding="unicode") + "\n")
    P._write(path, text)
    return path


def wcet_pair_problem(pattern: str, seed: int) -> Path:
    from conf_library import CLAIMS
    sil, faults = CLAIMS[pattern]
    return P.write_problem(f"pair_{pattern}/wcet_sweep_{seed}", [P.CONF_INPUTS / "chain2.sdf.xml"],
                           wcet_table(seed), P.platform_xml(1, 3), P.safety_xml(
                               {"P1": sil, "P2": sil}, faults),
                           P.constraints_xml("chain2", PERIOD_BOUND), problem_name="chain2")


def _wcet_tasks() -> Iterator[dict]:
    from conf_library import pair_bindings
    for seed in WCET_SEEDS:
        for pattern in WCET_PATTERNS:
            wcet_pair_problem(pattern, seed)            # written before the workers read it
            for v in WCET_VARIANTS:
                for b in pair_bindings(pattern):
                    yield {"seed": seed, "pattern": pattern, "variant_p1": v, "variant_p2": v,
                           "binding": b}


def _run_wcet(task) -> dict:
    from conf_library import c1b_row
    prob = wcet_pair_problem(task["pattern"], int(task["seed"]))
    where = RUNS / "wcet_sweep" / str(task["seed"]) / task["pattern"] / task["variant_p1"] / \
        task["binding"].replace("|", "__").replace(",", "-")
    row = c1b_row(task, prob, where)
    return {k: row.get(k, "") for k in WCET_FIELDS}


def wcet_sweep() -> int:
    table = Table(paths.CONF_RESULTS / "wcet_sweep.csv",
                  ["seed", "pattern", "variant_p1", "variant_p2", "binding"], WCET_FIELDS)
    from conf_library import WORKERS
    return run_all(table, _wcet_tasks(), _run_wcet, workers=WORKERS, quiet=True)
