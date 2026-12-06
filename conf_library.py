"""C1 and C2: the pattern library on small graphs, and its risk figure.

C1a. Every record and variant of SafeSADF's pattern library protects `P` in
the reference chain `Src -> P -> K` (SafeSADF/data/library) on cards: the
source and the sink on the io card (slot 0), every other node on a channel
card of its own, so that every placement relation holds. `P` has the SIL
and the fault model the record claims (`CLAIMS`).

C1b. The chain `Src -> P1 -> P2 -> K` (inputs/conf/chain2.sdf.xml), both
protected actors with the duplex standby or the degraded fallback (the
records with variants that fit four cards), every pair of variants, every
binding onto 2 to 4 cards that meets the placement relations (cards are
interchangeable: set partitions) and every static order per card consistent
with the data dependencies.

C2. The risk figure of the C1a records in two layouts (`own`: as C1a;
`io`: the monitors on the io card with the source and the sink, each
channel on a card of its own) and of the C1b designs that are Pareto-optimal
in (cards, nominal period, worst latency) per pair of variants; each with
its spare cores in mode `default` and, where the pattern has a spare, in
`slow`. Grid: coverage, beta (beta_D = beta/2), the failure rate of every
card; mission 87,600 h, proof tests every 8,760 h, restoration 8 h; process
safety times: none, one below the smallest latency of the design set, and
each of the design's own distinct exact latencies L, as L + 1 where the
design's next latency is above it, else L (the figure then is that of
PST = L, met, for any PST from L to the design's next latency;
`_pst_value`).

Every design is analysed with SDF3 (`safesadf.evaluate.analysis.analyse`)
and checked by the independent checker on the same files; C2's checker
recomputes the risk figure.
"""
from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator, Mapping
from fractions import Fraction
from pathlib import Path

import paths
import problems as P
from designs import (CHANNEL_ROLES, SPARE_ROLES, Active, active, build, canonical,
                     linear_extensions, meets_placement, problem_of, set_partitions,
                     topological_base)
from harness import Table, checker, run_all

WORKERS = max(1, (os.cpu_count() or 2) - 1)
RUNS = paths.RUNS / "conf"

# SIL and fault model of P per record: the highest SIL of the records that
# claim SIL 1 and 2, the lowest of those that claim SIL 3 and 4, and the
# fault class the record covers (as SafeSADF/tests/test_library.py).
CLAIMS = {"duplex_standby": (2, "random_hw"), "doer_checker_failsafe": (2, "random_hw"),
          "tmr_two_of_three": (3, "random_hw"), "recovery_block": (2, "systematic_sw"),
          "dual_two_of_two_standby": (3, "random_hw"), "degraded_fallback": (2, "random_hw")}
C1B_PATTERNS = ("duplex_standby", "degraded_fallback")
PERIOD_BOUND = 1000           # non-binding: the experiments measure, they do not filter
CHANNEL_CARDS = 5             # the dual 2-of-2 with every role on a card of its own


# ---------------------------------------------------------------------------
# Problems
# ---------------------------------------------------------------------------
def library_problem(pattern: str, rate: float | None = None,
                    risk: Mapping[str, float] | None = None, pst: float | None = None,
                    tag: str = "") -> Path:
    sil, faults = CLAIMS[pattern]
    name = f"lib_{pattern}" + (f"/{tag}" if tag else "")
    return P.write_problem(name, [P.DATA / "library" / "chain.sdf.xml"],
                           P.CONF_INPUTS / "library_WCETs.xml",
                           P.platform_xml(1, CHANNEL_CARDS, rate, rate),
                           P.safety_xml({"P": sil}, faults, risk),
                           P.constraints_xml("chain", PERIOD_BOUND, pst), problem_name="chain")


def pair_problem(pattern: str, rate: float | None = None,
                 risk: Mapping[str, float] | None = None, pst: float | None = None,
                 tag: str = "") -> Path:
    sil, faults = CLAIMS[pattern]
    name = f"pair_{pattern}" + (f"/{tag}" if tag else "")
    return P.write_problem(name, [P.CONF_INPUTS / "chain2.sdf.xml"],
                           P.CONF_INPUTS / "chain2_WCETs.xml",
                           P.platform_xml(1, 3, rate, rate),
                           P.safety_xml({"P1": sil, "P2": sil}, faults, risk),
                           P.constraints_xml("chain2", PERIOD_BOUND, pst), problem_name="chain2")


def variants(problem: Path, pattern: str) -> list[str]:
    p, _ = problem_of(str(problem))
    return [v.id for v in p.catalogue.pattern(pattern).all_variants]


# ---------------------------------------------------------------------------
# Layouts
# ---------------------------------------------------------------------------
ENDS = ("Src", "K")


def own_layout(act: Active) -> dict[str, int]:
    """Source and sink on slot 0, every other node on a slot of its own."""
    b = {n: 0 for n in ENDS}
    for i, n in enumerate((n for n in act.nodes if n not in ENDS), start=1):
        b[n] = i
    return b


def io_layout(act: Active) -> dict[str, int]:
    """Source, sink and every monitor on slot 0, every channel on a slot of
    its own."""
    b = {n: 0 for n in act.nodes if n in ENDS or act.role[n][1] not in CHANNEL_ROLES}
    for i, n in enumerate((n for n in act.nodes if n not in b), start=1):
        b[n] = i
    return b


def spare_slots(act: Active, binding: Mapping[str, int]) -> set[int]:
    return {binding[n] for n in act.of_class(SPARE_ROLES)}


# ---------------------------------------------------------------------------
# Analysis and check of one design
# ---------------------------------------------------------------------------
class CountingSdf3:
    """SafeSADF's SDF3 back end, counting its calls."""

    def __init__(self) -> None:
        from safesadf.evaluate.sdf3_backend import Sdf3Backend

        class Counting(Sdf3Backend):
            calls = 0

            def throughput(self, model):
                Counting.calls += 1
                return super().throughput(model)

            def latency(self, model, sequence, period, *a, **kw):
                Counting.calls += 1
                return super().latency(model, sequence, period, *a, **kw)
        self.backend = Counting()

    @property
    def calls(self) -> int:
        return type(self.backend).calls


_SDF3: CountingSdf3 | None = None


def sdf3() -> CountingSdf3:
    global _SDF3
    if _SDF3 is None:
        _SDF3 = CountingSdf3()
    return _SDF3


def analyse_and_check(problem: Path, design, where: Path, with_risk: bool = False) -> dict:
    """Analyse a design with SDF3, write the design and evaluation files to
    `where`, check them, and return the figures of both."""
    import time

    from safesadf.evaluate.analysis import analyse
    p, sup = problem_of(str(problem))
    where.mkdir(parents=True, exist_ok=True)
    back = sdf3()
    calls0 = back.calls
    t0 = time.perf_counter()
    a = analyse(p, design, back.backend, sup, with_risk=with_risk)
    t_an = time.perf_counter() - t0
    d_path, e_path = where / "design.json", where / "evaluation.json"
    design.save(d_path)
    a.save(e_path)
    v = checker().check(problem, d_path, e_path, where / "check.json")
    return {"analysis": a, "verdict": v, "analysis_s": round(t_an, 4),
            "sdf3_calls": back.calls - calls0}


def timing_columns(res: dict, app: str) -> dict:
    """The columns of C1a and C1b from an analysis and its check."""
    a, v = res["analysis"], res["verdict"]
    fig = v.get("figures", {})
    t = a.timing
    modes_exact = {m: str(Fraction(x)) for m, x in fig.get("mode_periods", {}).get(app, {}).items()}
    lat_exact = {u: str(Fraction(x)) for u, x in fig.get("latency", {}).get(app, {}).items()}
    period_exact = fig.get("period", {}).get(app)
    period_exact = str(Fraction(period_exact)) if period_exact is not None else ""
    c = a.costs
    return {
        "scenarios": len(t.health.names),
        "mode_periods": {m: round(x, 6) for m, x in t.mode_periods(app).items()},
        "mode_periods_exact": modes_exact,
        "period": t.period(app), "period_exact": period_exact,
        "throughput_exact": str(1 / Fraction(period_exact)) if period_exact else "",
        "nominal_period_exact": modes_exact.get("nominal", ""),
        "latency": {u: round(x, 6) for u, x in t.latency(app).items()},
        "latency_exact": lat_exact,
        "latency_max_exact": str(max(map(Fraction, lat_exact.values()))) if lat_exact else "",
        "cards": len(a.memory),
        "cost_total": c.total, "costs": {"hardware": c.hardware, "development": c.development,
                                         "partitioning": c.partitioning, "patterns": c.patterns,
                                         "promotion": c.promotion},
        "violations": [f"{x.kind} {x.subject}" for x in a.violations],
        "check_ok": bool(v.get("ok")), "check_failed": v.get("failed", []) + (
            [v["error"]] if "error" in v else []),
        "check_records": v.get("records", 0),
        "analysis_s": res["analysis_s"], "check_s": v.get("seconds", ""),
        "sdf3_calls": res["sdf3_calls"],
    }


TIMING_FIELDS = ["scenarios", "mode_periods", "mode_periods_exact", "period", "period_exact",
                 "throughput_exact", "nominal_period_exact", "latency", "latency_exact",
                 "latency_max_exact", "cards", "cost_total", "costs", "violations", "check_ok",
                 "check_failed", "check_records", "analysis_s", "check_s", "sdf3_calls"]


# ---------------------------------------------------------------------------
# C1a
# ---------------------------------------------------------------------------
# The exact period of every health mode on the card layout, by hand
# (SafeSADF/docs/patterns.md, column "cards"); the C1a layout is that one.
EXPECTED_C1A = {
    ("duplex_standby", "hot"): {"nominal": 14, "post_f1": 14},
    ("duplex_standby", "warm"): {"nominal": 14, "takeover_f1": 29, "post_f1": 14},
    ("duplex_standby", "cold"): {"nominal": 14, "takeover_f1": 29, "post_f1": 14},
    ("doer_checker_failsafe", "default"): {"nominal": 13, "post_f1": 3},
    ("tmr_two_of_three", "default"): {"nominal": 14, "post_f1": 14, "post_f2": 14, "post_f3": 14},
    ("recovery_block", "default"): {"nominal": 14, "takeover_f1": 20, "post_f1": 16},
    ("dual_two_of_two_standby", "hot"): {"nominal": 20, "post_f1": 20, "post_f2": 20,
                                         "post_f3": 20, "post_f4": 20},
    ("dual_two_of_two_standby", "cold"): {"nominal": 20, "takeover_f1": 50, "post_f1": 20,
                                          "takeover_f2": 50, "post_f2": 20, "post_f3": 20,
                                          "post_f4": 20},
    ("degraded_fallback", "hot"): {"nominal": 14, "post_f1": 8},
    ("degraded_fallback", "cold"): {"nominal": 14, "takeover_f1": 10, "post_f1": 8},
}
C1A_FIELDS = ["layout"] + TIMING_FIELDS + ["expected_mode_periods", "matches_expected"]


def c1a_tasks() -> Iterator[dict]:
    for pattern in CLAIMS:
        prob = library_problem(pattern)
        for v in variants(prob, pattern):
            yield {"pattern": pattern, "variant": v}


def _run_c1a(task) -> dict:
    pattern, variant = task["pattern"], task["variant"]
    prob = library_problem(pattern)
    act = active(prob, "chain", {"Src": "none", "P": pattern, "K": "none"})
    base = topological_base(act, own_layout(act))
    design = build(prob, act, {"Src": ("none", "default"), "P": (pattern, variant),
                               "K": ("none", "default")}, base)
    res = analyse_and_check(prob, design, RUNS / "c1a" / f"{pattern}_{variant}")
    cols = timing_columns(res, "chain")
    expected = EXPECTED_C1A[(pattern, variant)]
    cols.update(layout=canonical(base), expected_mode_periods=expected,
                matches_expected=cols["mode_periods_exact"] == {m: str(x) for m, x in
                                                                expected.items()})
    return cols


def c1a() -> int:
    """C1a: every record and variant of the library on the card layout."""
    table = Table(paths.CONF_RESULTS / "c1a_library.csv", ["pattern", "variant"], C1A_FIELDS)
    return run_all(table, c1a_tasks(), _run_c1a)


# ---------------------------------------------------------------------------
# C1b
# ---------------------------------------------------------------------------
C1B_FIELDS = ["status"] + TIMING_FIELDS + ["spare_shares_owner", "spare_shares_other"]
# a binding that is no design: a standby spare fires in no health scenario,
# because the loss it would take over from also takes away a node without a
# reaction (the source, the sink or a detector), so the application stops
NO_DESIGN = "no_design:spare_never_fires"


def parse_base(text: str) -> dict[int, list[str]]:
    return {i: blk.split(",") for i, blk in enumerate(text.split("|"))}


def pair_choice(pattern: str) -> dict[str, str]:
    return {"Src": "none", "P1": pattern, "P2": pattern, "K": "none"}


def pair_bindings(pattern: str) -> list[str]:
    """Every binding of the pair onto 2 to 4 cards that meets the placement
    relations, with every static order per card consistent with the data
    dependencies, as canonical text. The block of the source is slot 0."""
    prob = pair_problem(pattern)
    act = active(prob, "chain2", pair_choice(pattern))
    anc = act.ancestors()
    out = []
    for parts in set_partitions(list(act.nodes), 4):
        if len(parts) < 2:
            continue
        b = {n: i for i, blk in enumerate(parts) for n in blk}
        if not meets_placement(act, b):
            continue
        orders = [list(linear_extensions(blk, anc)) for blk in parts]

        def product(i: int, acc: list[list[str]]) -> Iterator[list[list[str]]]:
            if i == len(orders):
                yield list(acc)
                return
            for o in orders[i]:
                acc.append(o)
                yield from product(i + 1, acc)
                acc.pop()
        for combo in product(0, []):
            out.append(canonical(dict(enumerate(combo))))
    return out


def c1b_tasks() -> Iterator[dict]:
    for pattern in C1B_PATTERNS:
        prob = pair_problem(pattern)
        vs = variants(prob, pattern)
        bindings = pair_bindings(pattern)
        for v1 in vs:
            for v2 in vs:
                for b in bindings:
                    yield {"pattern": pattern, "variant_p1": v1, "variant_p2": v2, "binding": b}


def _shares(act: Active, binding: Mapping[str, int]) -> tuple[bool, bool]:
    """Whether a spare shares a card with the other protected actor's owner,
    and whether it shares a card with any node outside its own pattern."""
    owner_of = {n: act.role[n][0] for n in act.nodes}
    owner, other = False, False
    for s in act.of_class(SPARE_ROLES):
        mine = owner_of[s]
        for n in act.nodes:
            if binding[n] != binding[s] or owner_of[n] == mine:
                continue
            other = True
            if act.role[n][1] == "owner" and n in ("P1", "P2"):
                owner = True
    return owner, other


def _run_c1b(task) -> dict:
    prob = pair_problem(task["pattern"])
    where = RUNS / "c1b" / task["pattern"] / f"{task['variant_p1']}_{task['variant_p2']}" / \
        task["binding"].replace("|", "__").replace(",", "-")
    return c1b_row(task, prob, where)


def c1b_row(task, prob: Path, where: Path) -> dict:
    """One binding of C1b on the problem `prob`: its design, analysis and
    check, or the reason it is no design."""
    pattern = task["pattern"]
    act = active(prob, "chain2", pair_choice(pattern))
    base = parse_base(task["binding"])
    binding = {n: s for s, order in base.items() for n in order}
    from safesadf.design import DesignError
    try:
        design = build(prob, act, {"Src": ("none", "default"), "K": ("none", "default"),
                                   "P1": (pattern, task["variant_p1"]),
                                   "P2": (pattern, task["variant_p2"])}, base)
    except DesignError as e:
        # a card whose nodes fire in no health scenario (NO_DESIGN)
        if "which no scenario uses" not in str(e):
            raise
        return {"status": NO_DESIGN, "check_ok": "", "check_failed": [str(e)]}
    fired = {n for s in design.scenarios for n in design.binding(s)}
    never = sorted(n for n in binding if f"chain2.{n}" not in fired)
    if never:
        # the design file cannot bind a node that fires in no scenario
        return {"status": NO_DESIGN, "check_ok": "",
                "check_failed": [f"fires in no health scenario: {', '.join(never)}"]}
    res = analyse_and_check(prob, design, where)
    cols = timing_columns(res, "chain2")
    cols["spare_shares_owner"], cols["spare_shares_other"] = _shares(act, binding)
    cols["status"] = "design"
    return cols


def c1b() -> int:
    """C1b: two protected actors, every binding onto 2 to 4 cards."""
    table = Table(paths.CONF_RESULTS / "c1b_pairs.csv",
                  ["pattern", "variant_p1", "variant_p2", "binding"], C1B_FIELDS)
    return run_all(table, c1b_tasks(), _run_c1b, workers=WORKERS, quiet=True)


# ---------------------------------------------------------------------------
# C2
# ---------------------------------------------------------------------------
COVERAGE = (0.0, 0.6, 0.9, 0.99)
BETA = (0.02, 0.10, 0.20)                      # beta_D = beta / 2
LAMBDA_D = (0.5e-7, 2.5e-7, 0.5e-6, 2.5e-6, 0.5e-5, 2.5e-5)
MISSION, PROOF_TEST, MTTR = 87600.0, 8760.0, 8.0
C2_DESIGNS = paths.CONF_RESULTS / "c2_designs.csv"
C2_FIELDS = ["kind", "pattern", "variants", "layout", "base", "cards", "latency_exact", "late",
             "pfh", "unsafe", "safe", "pfh_checker", "check_ok", "check_failed",
             "analysis_s", "check_s"]
C2D_FIELDS = ["kind", "pattern", "variants", "layout", "base", "modes", "cards",
              "nominal_period_exact", "latency_exact", "psts", "check_ok", "check_failed"]


def _design_spec(kind: str, pattern: str, variants_: dict[str, str], layout: str,
                 base: dict[int, list[str]]) -> dict:
    v = ",".join(f"{a}={x}" for a, x in sorted(variants_.items()))
    return {"design_id": f"{kind}:{pattern}:{v}:{layout}", "kind": kind, "pattern": pattern,
            "variants": variants_, "layout": layout, "base": canonical(base)}


def _problem(spec: Mapping, **kw) -> Path:
    return (library_problem if spec["kind"] == "lib" else pair_problem)(spec["pattern"], **kw)


def _app(spec: Mapping) -> str:
    return "chain" if spec["kind"] == "lib" else "chain2"


def _build(spec: Mapping, spare_mode: str, prob: Path):
    pattern = spec["pattern"]
    vs = spec["variants"]
    if isinstance(vs, str):
        vs = json.loads(vs)
    actors = ["P"] if spec["kind"] == "lib" else ["P1", "P2"]
    choice = {"Src": "none", "K": "none", **{a: pattern for a in actors}}
    act = active(prob, _app(spec), choice)
    base = parse_base(spec["base"])
    binding = {n: s for s, order in base.items() for n in order}
    modes = {s: spare_mode for s in spare_slots(act, binding)}
    pats = {"Src": ("none", "default"), "K": ("none", "default"),
            **{a: (pattern, vs[a]) for a in actors}}
    return build(prob, act, pats, base, modes), modes


def c2_design_specs() -> list[dict]:
    """The C1a records in the layouts `own` and `io`, and the C1b designs
    that are Pareto-optimal in (cards, nominal period, worst latency) per
    pair of variants (a design without any latency counts as the worst)."""
    specs = []
    for pattern in CLAIMS:
        prob = library_problem(pattern)
        act = active(prob, "chain", {"Src": "none", "P": pattern, "K": "none"})
        for v in variants(prob, pattern):
            for layout, fn in (("own", own_layout), ("io", io_layout)):
                specs.append(_design_spec("lib", pattern, {"P": v}, layout,
                                          topological_base(act, fn(act))))
    rows = [r for r in Table(paths.CONF_RESULTS / "c1b_pairs.csv",
                             ["pattern", "variant_p1", "variant_p2", "binding"], C1B_FIELDS).rows()
            if r["status"] == "design" and r["check_ok"] == "True"]
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["pattern"], r["variant_p1"], r["variant_p2"]), []).append(r)
    for (pattern, v1, v2), rs in sorted(groups.items()):
        def obj(r):
            lat = r["latency_max_exact"]
            return (int(r["cards"]), Fraction(r["nominal_period_exact"]),
                    Fraction(lat) if lat else Fraction(10 ** 9))
        objs = [(obj(r), r) for r in rs]
        for o, r in objs:
            dominated = any(all(a <= b for a, b in zip(o2, o)) and o2 != o for o2, _ in objs)
            if not dominated:
                specs.append(_design_spec("pair", pattern, {"P1": v1, "P2": v2},
                                          r["binding"], parse_base(r["binding"])))
    return specs


def _spare_modes(spec: Mapping) -> list[str]:
    """`default`, and `slow` where the pattern has a spare."""
    prob = _problem(spec)
    actors = ["P"] if spec["kind"] == "lib" else ["P1", "P2"]
    act = active(prob, _app(spec), {"Src": "none", "K": "none",
                                    **{a: spec["pattern"] for a in actors}})
    return ["default", "slow"] if act.of_class(SPARE_ROLES) else ["default"]


def _run_c2_design(task) -> dict:
    """Timing and check of one C2 design without rates: its exact latencies."""
    spec = json.loads(task["spec"])
    prob = _problem(spec)
    design, modes = _build(spec, task["spare_mode"], prob)
    where = RUNS / "c2" / "designs" / f"{task['design_id']}_{task['spare_mode']}".replace(
        ":", "_").replace("|", "__").replace(",", "-").replace("=", "")
    res = analyse_and_check(prob, design, where)
    cols = timing_columns(res, _app(spec))
    lat = sorted({Fraction(x) for x in cols["latency_exact"].values()})
    return {"kind": spec["kind"], "pattern": spec["pattern"], "variants": spec["variants"],
            "layout": spec["layout"], "base": spec["base"], "modes": modes,
            "cards": cols["cards"], "nominal_period_exact": cols["nominal_period_exact"],
            "latency_exact": cols["latency_exact"], "psts": [str(x) for x in lat],
            "check_ok": cols["check_ok"], "check_failed": cols["check_failed"]}


def _pst_value(x: Fraction, nxt: Fraction | None) -> int:
    """The process safety time, a whole number in SafeSADF's inputs, that a
    takeover of exact latency `x` meets: x + 1, off the boundary, when the
    design's next latency `nxt` is above it, else x. SafeSADF's evaluator
    decides lateness on SDF3's latency with its relative tolerance once
    (1e-5), while that latency carries it twice, so at PST = x exactly it may
    call an exact x late; the checker's `risk` record shows it. The set of
    late units is the same for every PST from x up to the next latency, so
    the figure is that of PST = x, met."""
    if x.denominator != 1:
        raise ValueError(f"latency {x} is not a whole number")
    if nxt is None or nxt > x + 1:
        return int(x) + 1
    return int(x)


def c2_tasks(designs: list[dict], low: float) -> Iterator[dict]:
    for d in designs:
        spec = {k: d[k] for k in ("kind", "pattern", "layout", "base")}
        spec["variants"] = json.loads(d["variants"])
        lats = [Fraction(x) for x in json.loads(d["psts"])]
        psts = ["none", str(low)] + [str(_pst_value(x, n))
                                     for x, n in zip(lats, lats[1:] + [None])]
        for lam in LAMBDA_D:
            for c in COVERAGE:
                for beta in BETA:
                    for pst in dict.fromkeys(psts):
                        yield {"design_id": d["design_id"], "spare_mode": d["spare_mode"],
                               "coverage": c, "beta": beta, "lambda_d": lam, "pst": pst,
                               "spec": json.dumps(spec)}


def _run_c2(task) -> dict:
    spec = json.loads(task["spec"])
    c, beta, lam, pst = task["coverage"], task["beta"], task["lambda_d"], task["pst"]
    risk = {"coverage": c, "beta": beta, "beta_detected": beta / 2, "mission_time": MISSION,
            "repair_time": MTTR, "proof_test_interval": PROOF_TEST}
    pst_v = None if pst == "none" else int(float(pst))
    tag = f"l{lam!r}_c{c!r}_b{beta!r}_pst{pst}"
    prob = _problem(spec, rate=lam, risk=risk, pst=pst_v, tag=tag)
    design, _ = _build(spec, task["spare_mode"], prob)
    work = paths.TMP / "work" / f"c2_{os.getpid()}"
    res = analyse_and_check(prob, design, work, with_risk=True)
    a, v = res["analysis"], res["verdict"]
    app = _app(spec)
    if not v.get("ok"):
        keep = RUNS / "c2" / "failed" / f"{task['design_id']}_{task['spare_mode']}_{tag}".replace(
            ":", "_").replace("|", "__").replace(",", "-").replace("=", "")
        shutil.copytree(work, keep, dirs_exist_ok=True)
    fig = v.get("figures", {}).get("risk", {})
    x = a.risk.applications[app]
    return {"kind": spec["kind"], "pattern": spec["pattern"], "variants": spec["variants"],
            "layout": spec["layout"], "base": spec["base"], "cards": len(a.memory),
            "latency_exact": {u: str(Fraction(y)) for u, y in
                              v.get("figures", {}).get("latency", {}).get(app, {}).items()},
            "late": sorted(a.timing.late(app)), "pfh": a.risk.pfh, "unsafe": x.unsafe,
            "safe": x.safe, "pfh_checker": fig.get("pfh", ""), "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
            "analysis_s": res["analysis_s"], "check_s": v.get("seconds", "")}


# The anchor: SafeSADF's own risk example (SafeSADF/data/risk: io card at
# 5e-7, channel cards at 5e-6 per hour, coverage 0.9, beta 0.02, beta_D 0.01,
# PST 50) with the cold duplex, the spare's core in `default` or `slow`; the
# PFH that SafeSADF/docs/design.md (Risk figure) reports for it.
ANCHOR_EXPECTED = {"default": 5.37e-07, "slow": 4.05e-06}
ANCHOR_FIELDS = ["latency_exact", "late", "pfh", "expected_pfh", "matches_expected",
                 "pfh_checker", "check_ok", "check_failed"]


def _run_c2_anchor(task) -> dict:
    prob = P.DATA / "risk" / "chain.yaml"
    act = active(prob, "chain", {"Src": "none", "P": "duplex_standby", "K": "none"})
    binding = io_layout(act)
    design = build(prob, act, {"Src": ("none", "default"), "P": ("duplex_standby", "cold"),
                               "K": ("none", "default")}, topological_base(act, binding),
                   {s: task["spare_mode"] for s in spare_slots(act, binding)})
    res = analyse_and_check(prob, design, RUNS / "c2" / "anchor" / task["spare_mode"],
                            with_risk=True)
    a, v = res["analysis"], res["verdict"]
    exp = ANCHOR_EXPECTED[task["spare_mode"]]
    return {"latency_exact": {u: str(Fraction(y)) for u, y in
                              v.get("figures", {}).get("latency", {}).get("chain", {}).items()},
            "late": sorted(a.timing.late("chain")), "pfh": a.risk.pfh, "expected_pfh": exp,
            "matches_expected": f"{a.risk.pfh:.2e}" == f"{exp:.2e}",
            "pfh_checker": v.get("figures", {}).get("risk", {}).get("pfh", ""),
            "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else [])}


def c2() -> int:
    """C2: the anchor, the design set with its exact latencies, then the
    risk figure of every design over the grid and its process safety
    times."""
    atable = Table(paths.CONF_RESULTS / "c2_anchor.csv", ["spare_mode"], ANCHOR_FIELDS)
    run_all(atable, ({"spare_mode": m} for m in ANCHOR_EXPECTED), _run_c2_anchor)
    dtable = Table(C2_DESIGNS, ["design_id", "spare_mode"], C2D_FIELDS)
    specs = c2_design_specs()
    dtasks = [{"design_id": s["design_id"], "spare_mode": m, "spec": json.dumps(s)}
              for s in specs for m in _spare_modes(s)]
    n = run_all(dtable, dtasks, _run_c2_design, workers=WORKERS, quiet=True)
    designs = [r for r in dtable.rows() if r["check_ok"] == "True"]
    bad = [r["design_id"] for r in dtable.rows() if r["check_ok"] != "True"]
    if bad:
        raise SystemExit(f"c2: designs that fail the checker: {bad}")
    lats = [Fraction(x) for d in designs for x in json.loads(d["psts"])]
    low = int(min(lats)) - 1 if lats else 1
    table = Table(paths.CONF_RESULTS / "c2_risk.csv",
                  ["design_id", "spare_mode", "coverage", "beta", "lambda_d", "pst"], C2_FIELDS)
    return n + run_all(table, c2_tasks(designs, low), _run_c2, workers=WORKERS, quiet=True)
