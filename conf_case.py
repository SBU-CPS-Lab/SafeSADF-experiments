"""C4: the UAV case study with real modes, its pattern and mapping alternatives.

The application is the UAV of Medina, Borde and Pautet (SIES 2016) as
SafeSADF/data/case_study models it: `uav` with the criticality scenarios
`lo` and `hi`, and `video`. Avoid and Stab (SIL 3) take each of the patterns
admissible at SIL 3: triple modular redundancy, or the dual 2-of-2 with a
standby pair, hot or cold (9 pattern pairs); every other actor has none. The
platform is the case study's with five channel cards instead of three (the
dual 2-of-2 needs four), and the WCET table the case study's with the times
of the dual 2-of-2's selector and takeover added
(inputs/conf/case_study_dual_WCETs.xml).

Bindings (`bindings`). Nav and the voters or selectors stay on the io card,
as in the case study's design. The channels of Avoid and Stab go to channel
cards in every way that the DIFFERENT_FCR relations allow (at most one
channel of each actor per card; cards are interchangeable). Log and Shar
(one block: a chain whose loss reaction is the same `drop`) and Video go
each to the io card or to any channel card in use. The three channels of a
TMR are interchangeable (the same program, each feeding the voter, which is
on the io card), so bindings that differ only by a permutation of them are
enumerated once. Every card runs its nodes in one static order, the
topological order of the `lo` graph with ties broken in the order of the
roles of Avoid, Nav, the roles of Stab, Log, Shar, Video, which gives the
case study's own design its orders. Every core runs in mode `default`,
provisioned for SIL 3.

Rows. `c4_designs.csv`: one row per design, analysed with SDF3 with the
risk figure without the latency coupling (no process safety time) and a
period bound that binds nothing (1000), and checked by the independent
checker; the period of every combined scenario also exactly
(`safesadf.check.maxplus` on the evaluator's models). `c4_risk.csv`: the
risk figure at the process safety times of 50, 75 and 100 ms (one, one and a
half and two periods of 50 ms), only where the set of late units differs
from that of the next larger level (or from no PST), the PST written off the
boundary of an exact latency. `c4_anchor.csv`: the case study's own design
on its own problem and on the C4 problem.
"""
from __future__ import annotations

import functools
import itertools
import os
import shutil
from collections.abc import Iterator, Mapping, Sequence
from fractions import Fraction
from pathlib import Path

import paths
import problems as P
from conf_library import NO_DESIGN, analyse_and_check
from designs import CHANNEL_ROLES, canonical, problem_of, set_partitions
from harness import Table, run_all

WORKERS = max(1, (os.cpu_count() or 2) - 1)
RUNS = paths.RUNS / "conf" / "c4"
CASE = P.DATA / "case_study"
DUAL_WCETS = P.CONF_INPUTS / "case_study_dual_WCETs.xml"
CHANNEL_CARDS = 5                   # with the io card: six cards
IO_RATE, CHANNEL_RATE = 5e-7, 5e-6  # as SafeSADF/data/case_study/platform.xml
BOUND = 1000                        # non-binding; Medina's 50 ms is applied in make_macros
PERIOD_MS = 50                      # Medina, Sec. IV.A
PST_LEVELS = (100, 75, 50)          # 2, 1.5 and 1 periods, largest first
PATTERNS = {"tmr": "tmr_two_of_three", "dual": "dual_two_of_two_standby"}
PROTECTED = ("Avoid", "Stab")
ORDER = ("Avoid", "Nav", "Stab", "Log", "Shar")      # tie-break of the static orders
LO_BLOCKS = {"LS": ("Log", "Shar"), "V": ("Video",)}


# ---------------------------------------------------------------------------
# Problem
# ---------------------------------------------------------------------------
def wcets() -> Path:
    return P.wcet_with(CASE / "WCETs.xml", DUAL_WCETS, "case_study_dual")


def constraints_xml(pst: int | None) -> str:
    p = "" if pst is None else f' process_safety_time="{pst}"'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!-- Written by conf_case.py: a period bound that binds nothing (Medina\'s\n'
            '     50 ms is applied to the exact figures in make_macros.py); the process\n'
            '     safety time of the row (PARAMETERS.md). -->\n'
            '<designConstraints>\n'
            f'  <constraint app_name="uav" period="{BOUND}"{p}/>\n'
            f'  <constraint app_name="video" period="{BOUND}"/>\n'
            '</designConstraints>\n')


@functools.lru_cache(maxsize=None)
def problem(pst: int | None = None) -> Path:
    """The C4 problem; the case study's safety specification as it is."""
    tag = "" if pst is None else f"/pst{pst}"
    return P.write_problem(f"c4_uav{tag}", [CASE / "uav.fsmsadf.xml", CASE / "video.sdf.xml"],
                           wcets(), P.platform_xml(1, CHANNEL_CARDS, IO_RATE, CHANNEL_RATE,
                                                   modes=("default",)),
                           (CASE / "safety.xml").read_text(), constraints_xml(pst),
                           problem_name="uav")


# ---------------------------------------------------------------------------
# Nodes, orders and designs
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=None)
def roles(kind: str) -> tuple[str, ...]:
    p, _ = problem_of(str(problem()))
    return ("owner",) + tuple(c.role for c in p.catalogue.pattern(PATTERNS[kind]).components)


@functools.lru_cache(maxsize=None)
def node(actor: str, kind: str, role: str) -> str:
    """The qualified node of a role of the pattern of `actor`."""
    _, sup = problem_of(str(problem()))
    return "uav." + sup.scenario("uav", "lo").node_of(actor, PATTERNS[kind], role)


def channels(actor: str, kind: str) -> list[str]:
    return [node(actor, kind, r) for r in roles(kind) if r in CHANNEL_ROLES]


def monitor(actor: str, kind: str) -> str:
    (m,) = [node(actor, kind, r) for r in roles(kind) if r not in CHANNEL_ROLES]
    return m


@functools.lru_cache(maxsize=None)
def global_order(ka: str, ks: str) -> tuple[str, ...]:
    """The topological order of the zero-token edges of `lo` under the
    pattern pair, ties broken by (actor in ORDER, role), then Video."""
    _, sup = problem_of(str(problem()))
    lo = sup.scenario("uav", "lo")
    kinds = {"Avoid": ka, "Stab": ks}
    choice = {a: PATTERNS[kinds[a]] if a in kinds else "none" for a in ORDER}
    g = lo.active_graph(choice)
    names = ["uav." + a.name for a in g.actors]
    preds = {n: {"uav." + c.src for c in g.channels
                 if "uav." + c.dst == n and c.initial_tokens == 0 and c.src != c.dst}
             for n in names}
    rank = {}
    for a in ORDER:
        if a in kinds:
            for i, r in enumerate(roles(kinds[a])):
                rank[node(a, kinds[a], r)] = (ORDER.index(a), i)
        else:
            rank["uav." + a] = (ORDER.index(a), 0)
    if set(rank) != set(names):
        raise AssertionError(f"nodes {sorted(set(names) ^ set(rank))} not ranked")
    out: list[str] = []
    while len(out) < len(names):
        ready = [n for n in names if n not in out and preds[n] <= set(out)]
        out.append(min(ready, key=rank.__getitem__))
    return tuple(out) + ("video.Video",)


def sil_of(qnode: str) -> int:
    p, _ = problem_of(str(problem()))
    app, name = qnode.split(".", 1)
    if app == "video":
        return p.required_sil("video", "Video")
    for a in PROTECTED:
        if name == a or name.startswith(a + "_"):
            return p.required_sil("uav", a)
    return p.required_sil("uav", name)


def build(prob: Path, ka: str, va: str, ks: str, vs: str, base: Mapping[int, Sequence[str]]):
    """The design of a pattern pair and base orders (qualified names)."""
    from safesadf.design import CoreConfig, Design, PatternChoice
    from safesadf.patterns.modes import compose, scenario_orders
    p, sup = problem_of(str(prob))
    patterns = {"uav.Avoid": PatternChoice(PATTERNS[ka], va),
                "uav.Stab": PatternChoice(PATTERNS[ks], vs),
                **{f"uav.{a}": PatternChoice("none") for a in ("Nav", "Log", "Shar")},
                "video.Video": PatternChoice("none")}
    binding = {n: s for s, order in base.items() for n in order}
    health = compose(p, patterns, binding, superposition=sup)
    cores = {s: CoreConfig("default", max(sil_of(n) for n in base[s])) for s in base}
    return Design(patterns, cores, scenario_orders(health, base), problem=p.name)


def parse_base(text: str) -> dict[int, list[str]]:
    return {i: blk.split(",") for i, blk in enumerate(text.split("|"))}


# ---------------------------------------------------------------------------
# Bindings
# ---------------------------------------------------------------------------
def _key(blocks: Sequence[Sequence[str]], io: Sequence[str],
         perms: Sequence[Mapping[str, str]]) -> tuple:
    """The class of a binding under the permutations of TMR channels."""
    best = None
    for m in perms:
        k = (tuple(sorted(m.get(x, x) for x in io)),
             tuple(sorted(tuple(sorted(m.get(x, x) for x in b)) for b in blocks)))
        best = k if best is None or k < best else best
    return best


def _perms(actor: str, kind: str) -> list[dict[str, str]]:
    ch = channels(actor, kind)
    if kind != "tmr":
        return [{}]
    return [dict(zip(ch, p)) for p in itertools.permutations(ch)]


@functools.lru_cache(maxsize=None)
def bindings(ka: str, ks: str) -> tuple[str, ...]:
    """Every binding of the pattern pair in the family of the module
    docstring, one per class, as canonical text (slot 0, the io card,
    first)."""
    ca, cs = channels("Avoid", ka), channels("Stab", ks)
    perms = [a | s for a in _perms("Avoid", ka) for s in _perms("Stab", ks)]
    fixed = [monitor("Avoid", ka), "uav.Nav", monitor("Stab", ks)]
    order = {n: i for i, n in enumerate(global_order(ka, ks))}
    lo = {b: [f"uav.{a}" if a != "Video" else "video.Video" for a in LO_BLOCKS[b]]
          for b in LO_BLOCKS}
    seen, out = set(), []
    for parts in set_partitions(ca + cs, CHANNEL_CARDS):
        if any(sum(x in ca for x in b) > 1 or sum(x in cs for x in b) > 1 for b in parts):
            continue
        for ls in range(-1, len(parts)):
            for v in range(-1, len(parts)):
                blocks = [list(b) for b in parts]
                io = list(fixed)
                for name, where in (("LS", ls), ("V", v)):
                    (io if where < 0 else blocks[where]).extend(lo[name])
                k = _key(blocks, io, perms)
                if k in seen:
                    continue
                seen.add(k)
                base = {0: io, **{i + 1: b for i, b in enumerate(blocks)}}
                out.append(canonical({s: sorted(o, key=order.__getitem__)
                                      for s, o in base.items()}))
    return tuple(out)


def class_key(ka: str, ks: str, base_text: str) -> tuple:
    base = parse_base(base_text)
    perms = [a | s for a in _perms("Avoid", ka) for s in _perms("Stab", ks)]
    return _key([base[s] for s in sorted(base) if s != 0], base[0], perms)


def design_tasks() -> Iterator[dict]:
    for ka in PATTERNS:
        for ks in PATTERNS:
            p, _ = problem_of(str(problem()))
            vas = [v.id for v in p.catalogue.pattern(PATTERNS[ka]).all_variants]
            vss = [v.id for v in p.catalogue.pattern(PATTERNS[ks]).all_variants]
            for b in bindings(ka, ks):
                for va in vas:
                    for vs in vss:
                        yield {"pattern_avoid": PATTERNS[ka], "variant_avoid": va,
                               "pattern_stab": PATTERNS[ks], "variant_stab": vs, "binding": b}


KIND = {v: k for k, v in PATTERNS.items()}


# ---------------------------------------------------------------------------
# Figures of one design
# ---------------------------------------------------------------------------
def to_plain(model) -> dict:
    """A SafeSADF FsmSadf model as plain data for `safesadf.check.maxplus`."""
    return {"scenarios": {s.name: {"actors": dict(s.exec_time),
                                   "channels": [{"name": c.name, "src": c.src, "dst": c.dst,
                                                 "prod": c.prod, "cons": c.cons,
                                                 "tokens": list(c.tokens), "free": c.free}
                                                for c in s.channels]}
                          for s in model.scenarios},
            "states": {q.name: {"scenario": q.scenario, "next": list(q.successors)}
                       for q in model.states},
            "initial": model.initial}


def scenario_periods(prob: Path, design, analysis) -> tuple[dict, dict, float]:
    """Per combined scenario of each group: SDF3's period when it repeats on
    its own, and the exact one; the largest relative distance."""
    import time

    from safesadf.check import maxplus
    from safesadf.evaluate.timing import mode_models
    p, sup = problem_of(str(prob))
    t0 = time.perf_counter()
    sdf3, exact, rel = {}, {}, 0.0
    groups = {g.applications: g for g in analysis.timing.groups}
    for gm in mode_models(p, design, sup):
        name = "+".join(gm.applications)
        plain = to_plain(gm.model)
        found = groups[gm.applications].period
        sdf3[name] = {s: round(v, 6) for s, v in found.items()}
        exact[name] = {}
        for s in found:
            x = maxplus.period(plain, s)
            exact[name][s] = str(x)
            rel = max(rel, abs(found[s] - float(x)) / float(x))
    return {"sdf3": sdf3, "exact": exact}, {"seconds": round(time.perf_counter() - t0, 4)}, rel


def _figures(res: dict) -> dict:
    a, v = res["analysis"], res["verdict"]
    fig = v.get("figures", {})
    t = a.timing
    apps = ("uav", "video")
    c = a.costs
    risk = fig.get("risk", {})
    out = {
        "scenarios": len(t.health.names), "health_modes": len(t.health.health_modes),
        "mode_periods": {x: {m: round(y, 6) for m, y in t.mode_periods(x).items()} for x in apps},
        "mode_periods_exact": {x: {m: str(Fraction(y)) for m, y in
                                   fig.get("mode_periods", {}).get(x, {}).items()} for x in apps},
        "period": {x: t.period(x) for x in apps},
        "period_exact": {x: str(Fraction(fig["period"][x]))
                         for x in apps if x in fig.get("period", {})},
        "latency": {x: {u: round(y, 6) for u, y in t.latency(x).items()} for x in apps},
        "latency_exact": {x: {u: str(Fraction(y)) for u, y in
                              fig.get("latency", {}).get(x, {}).items()} for x in apps},
        "cards": len(a.memory), "cost_total": c.total,
        "costs": {"hardware": c.hardware, "development": c.development,
                  "partitioning": c.partitioning, "patterns": c.patterns,
                  "promotion": c.promotion},
        "violations": [f"{x.kind} {x.subject}" for x in a.violations],
        "check_ok": bool(v.get("ok")),
        "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
        "check_records": v.get("records", 0),
        "analysis_s": res["analysis_s"], "check_s": v.get("seconds", ""),
        "sdf3_calls": res["sdf3_calls"],
    }
    if a.risk is not None:
        out.update(pfh=a.risk.pfh,
                   pfh_apps={x: r.pfh for x, r in a.risk.applications.items()},
                   unsafe={x: r.unsafe for x, r in a.risk.applications.items()},
                   safe={x: r.safe for x, r in a.risk.applications.items()},
                   pfh_checker=risk.get("pfh", ""))
    return out


FIG_FIELDS = ["scenarios", "health_modes", "mode_periods", "mode_periods_exact", "period",
              "period_exact", "latency", "latency_exact", "cards", "cost_total", "costs", "pfh",
              "pfh_apps", "unsafe", "safe", "pfh_checker", "violations", "check_ok",
              "check_failed", "check_records", "analysis_s", "check_s", "sdf3_calls"]


def _work() -> Path:
    return paths.TMP / "work" / f"c4_{os.getpid()}"


def _keep(work: Path, name: str) -> None:
    keep = RUNS / "failed" / name.replace("|", "__").replace(",", "-").replace(":", "_")
    shutil.copytree(work, keep, dirs_exist_ok=True)


def _shape(base: Mapping[int, Sequence[str]], ka: str, ks: str) -> dict:
    ca, cs = set(channels("Avoid", ka)), set(channels("Stab", ks))
    shared = sum(1 for s, o in base.items() if s and ca & set(o) and cs & set(o))
    return {"channel_cards": sum(1 for s in base if s),
            "shared_cards": shared,
            "log_shar": "io" if "uav.Log" in base[0] else "channel",
            "video": "io" if "video.Video" in base[0] else "channel"}


def _run_design(task) -> dict:
    from safesadf.design import DesignError
    ka, ks = KIND[task["pattern_avoid"]], KIND[task["pattern_stab"]]
    prob = problem()
    base = parse_base(task["binding"])
    shape = _shape(base, ka, ks)
    try:
        design = build(prob, ka, task["variant_avoid"], ks, task["variant_stab"], base)
    except DesignError as e:
        if "which no scenario uses" not in str(e):
            raise
        return {"status": NO_DESIGN, **shape, "check_ok": "", "check_failed": [str(e)]}
    fired = {n for s in design.scenarios for n in design.binding(s)}
    never = sorted(n for o in base.values() for n in o if n not in fired)
    if never:
        return {"status": NO_DESIGN, **shape, "check_ok": "",
                "check_failed": [f"fires in no health scenario: {', '.join(never)}"]}
    work = _work()
    res = analyse_and_check(prob, design, work, with_risk=True)
    cols = _figures(res)
    sp, t, rel = scenario_periods(prob, design, res["analysis"])
    cols.update(status="design", **shape, scenario_periods=sp["sdf3"],
                scenario_periods_exact=sp["exact"], scenario_rel_max=rel, exact_s=t["seconds"])
    if not cols["check_ok"]:
        _keep(work, f"{task['variant_avoid']}_{task['variant_stab']}_{task['binding']}")
    return cols


DESIGN_KEY = ["pattern_avoid", "variant_avoid", "pattern_stab", "variant_stab", "binding"]
DESIGN_FIELDS = ["status", "channel_cards", "shared_cards", "log_shar", "video"] + FIG_FIELDS + [
    "scenario_periods", "scenario_periods_exact", "scenario_rel_max", "exact_s"]
RISK_FIELDS = ["pst", "late", "latency_exact", "pfh", "pfh_apps", "unsafe", "safe",
               "pfh_checker", "check_ok", "check_failed", "analysis_s", "check_s"]


# ---------------------------------------------------------------------------
# Risk at the process safety times
# ---------------------------------------------------------------------------
def pst_written(level: int, latencies: Sequence[Fraction]) -> int:
    """The PST written for a level: the level itself, or level + 1 when an
    exact latency equals the level (SafeSADF's evaluator decides lateness
    with SDF3's tolerance once while its latency carries it twice, so at
    PST = L it may call an exact L late) and none equals level + 1; the set
    of late units is the same."""
    if level not in latencies:
        return level
    if level + 1 not in latencies:
        return level + 1
    return level


def risk_levels(row: Mapping[str, str]) -> list[tuple[int, int, list[str]]]:
    """(level, PST written, late units) of a design row at every PST level
    whose set of late units differs from that of the next larger level (no
    PST: none late). Latencies may be fractions; the levels are whole."""
    import json
    lat = {u: Fraction(x) for u, x in json.loads(row["latency_exact"]).get("uav", {}).items()}
    out, prev = [], set()
    for level in PST_LEVELS:
        late = {u for u, x in lat.items() if x > level}
        if late != prev:
            out.append((level, pst_written(level, list(lat.values())), sorted(late)))
        prev = late
    return out


def _run_risk(task) -> dict:
    ka, ks = KIND[task["pattern_avoid"]], KIND[task["pattern_stab"]]
    prob = problem(int(task["pst"]))
    design = build(prob, ka, task["variant_avoid"], ks, task["variant_stab"],
                   parse_base(task["binding"]))
    work = _work()
    res = analyse_and_check(prob, design, work, with_risk=True)
    a, v = res["analysis"], res["verdict"]
    fig = v.get("figures", {})
    if not v.get("ok"):
        _keep(work, f"pst{task['pst']}_{task['variant_avoid']}_{task['variant_stab']}_"
                    f"{task['binding']}")
    return {"pst": task["pst"], "late": sorted(a.timing.late("uav")),
            "latency_exact": {u: str(Fraction(y)) for u, y in
                              fig.get("latency", {}).get("uav", {}).items()},
            "pfh": a.risk.pfh, "pfh_apps": {x: r.pfh for x, r in a.risk.applications.items()},
            "unsafe": {x: r.unsafe for x, r in a.risk.applications.items()},
            "safe": {x: r.safe for x, r in a.risk.applications.items()},
            "pfh_checker": fig.get("risk", {}).get("pfh", ""), "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
            "analysis_s": res["analysis_s"], "check_s": v.get("seconds", "")}


# ---------------------------------------------------------------------------
# Anchor: the case study's own design
# ---------------------------------------------------------------------------
# SafeSADF/data/case_study/README.md and SafeSADF/docs/usage.md
ANCHOR_EXPECTED = {"scenarios": 10, "period": "45", "latency": {"f1": "45", "f2": "90", "f3": "45"},
                   "cost_total": 6284, "pfh": 1.028e-06}
ANCHOR_FIELDS = ["binding", "binding_in_c4"] + FIG_FIELDS + ["expected", "matches_expected"]


def reference_base(design) -> dict[int, list[str]]:
    """The base orders of the case study's design: the nominal `lo`
    scenario holds every node."""
    return {s: list(o) for s, o in design.scenarios["nominal__lo"].items()}


def _run_anchor(task) -> dict:
    from safesadf.design import Design
    ref = Design.load(CASE / "uav.design.json")
    if task["problem"] == "tool":
        prob = CASE / "case_study.yaml"
        design = ref
    else:
        prob = problem(100)
        design = build(prob, "tmr", "default", "tmr", "default", reference_base(ref))
    res = analyse_and_check(prob, design, RUNS / "anchor" / task["problem"], with_risk=True)
    cols = _figures(res)
    base = reference_base(ref)
    text = canonical(base)
    key = class_key("tmr", "tmr", text)
    mine = [b for b in bindings("tmr", "tmr") if class_key("tmr", "tmr", b) == key]
    exact = cols["mode_periods_exact"]["uav"]
    match = (cols["scenarios"] == ANCHOR_EXPECTED["scenarios"]
             and set(exact.values()) == {ANCHOR_EXPECTED["period"]}
             and cols["latency_exact"]["uav"] == ANCHOR_EXPECTED["latency"]
             and cols["cost_total"] == ANCHOR_EXPECTED["cost_total"]
             and f"{cols['pfh']:.3e}" == f"{ANCHOR_EXPECTED['pfh']:.3e}")
    cols.update(binding=text, binding_in_c4=mine[0] if len(mine) == 1 else "",
                expected=ANCHOR_EXPECTED, matches_expected=match)
    return cols


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------
def c4() -> int:
    """C4: the anchor, every design of the binding family, then the risk
    figure at the process safety times where it changes."""
    problem()
    atable = Table(paths.CONF_RESULTS / "c4_anchor.csv", ["problem"], ANCHOR_FIELDS)
    n = run_all(atable, ({"problem": x} for x in ("tool", "c4")), _run_anchor)
    dtable = Table(paths.CONF_RESULTS / "c4_designs.csv", DESIGN_KEY, DESIGN_FIELDS)
    n += run_all(dtable, design_tasks(), _run_design, workers=WORKERS, quiet=True)
    rows = dtable.rows()
    bad = [r["binding"] for r in rows if r["status"] == "design" and r["check_ok"] != "True"]
    if bad:
        raise SystemExit(f"c4: {len(bad)} designs fail the checker, e.g. {bad[:3]}")
    tasks = [{**{k: r[k] for k in DESIGN_KEY}, "pst_level": level, "pst": pst}
             for r in rows if r["status"] == "design"
             for level, pst, _ in risk_levels(r)]
    for pst in sorted({t["pst"] for t in tasks}):
        problem(pst)                # written once, before the worker processes read it
    rtable = Table(paths.CONF_RESULTS / "c4_risk.csv", DESIGN_KEY + ["pst_level"], RISK_FIELDS)
    n += run_all(rtable, tasks, _run_risk, workers=WORKERS, quiet=True)
    return n
