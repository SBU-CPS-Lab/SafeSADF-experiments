"""C6: the cost of the analysis.

How the number of health scenarios and the time of the analysis and of the
check grow with the number of protected actors and of fault units, and how
far SDF3's figures lie from the exact ones.

- Chains `Src -> A1 -> ... -> Ak -> K` (written to results/tmp/, every Ai of
  task type P with the times of inputs/conf/library_WCETs.xml), k = 1, 2, 4,
  8, 16, 32, each Ai protected by the cold duplex standby (SIL 2) or by
  triple modular redundancy (SIL 3). Source, sink, detectors and voters are
  on the io card (slot 0). Layout `own`: every channel on a card of its own,
  so the fault units grow with k (2k or 3k channel cards). Layout `shared`:
  all owners on card 1, the spares or second replicas on card 2, the third
  replicas on card 3, so the fault units stay fixed and the graph grows.
- The case study's reference design (SafeSADF/data/case_study).
- SDF3's `mp3decoder` with its largest actor without a self-loop protected
  by the cold duplex standby (`derive_sdf3.py`; inputs in build/).

Every value is illustrative except where a source is named; the rates and
risk parameters are those of SafeSADF/data/risk. The analysis is SafeSADF's
with SDF3 (per-mode timing, latencies, costs; then the risk figure, timed
apart); the check is the independent checker on the same files.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import paths
import problems as P
from conf_library import CHANNEL_ROLES, RUNS, sdf3
from designs import active, build, problem_of, topological_base
from harness import Table, checker, run_all

KS = (1, 2, 4, 8, 16, 32)
PATTERNS = {"duplex_standby": ("cold", 2), "tmr_two_of_three": ("default", 3)}
LAYOUTS = ("own", "shared")
RATE = 5e-6
RISK = {"coverage": 0.9, "beta": 0.02, "beta_detected": 0.01, "mission_time": 87600.0,
        "repair_time": 8.0, "proof_test_interval": 8760.0}
C6_FIELDS = ["actors", "nodes", "units", "scenarios", "health_modes", "sdf3_calls",
             "analysis_s", "risk_s", "check_s", "check_records", "max_rel_period",
             "max_rel_mode_period", "max_rel_latency", "period_exact", "pfh", "pfh_checker",
             "check_ok", "check_failed"]


def chain_xml(k: int) -> Path:
    """The chain of k protected actors, as an SDF3 file in results/tmp/."""
    names = ["Src"] + [f"A{i}" for i in range(1, k + 1)] + ["K"]
    lines = ['<?xml version="1.0"?>',
             f"<!-- Written by conf_scaling.py: a chain of {k} actors of task type P between",
             "     a source and a sink (illustrative). -->",
             '<sdf3 version="1.0" type="sdf">', f'  <applicationGraph name="chain{k}">',
             f'    <sdf name="chain{k}" type="Chain">']
    for i, n in enumerate(names):
        typ = "P" if n.startswith("A") else n
        lines.append(f'      <actor name="{n}" type="{typ}">')
        if i > 0:
            lines.append('        <port name="i" type="in" rate="1"/>')
        if i < len(names) - 1:
            lines.append('        <port name="o" type="out" rate="1"/>')
        lines.append("      </actor>")
    for i in range(len(names) - 1):
        lines.append(f'      <channel name="c{i}" srcActor="{names[i]}" srcPort="o" '
                     f'dstActor="{names[i + 1]}" dstPort="i"/>')
    lines += ["    </sdf>", "  </applicationGraph>", "</sdf3>"]
    path = paths.TMP / "c6" / f"chain{k}.sdf.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
    return path


def chain_problem(pattern: str, k: int) -> Path:
    sil = PATTERNS[pattern][1]
    return P.write_problem(f"c6_chain{k}_{pattern}", [chain_xml(k)],
                           P.CONF_INPUTS / "library_WCETs.xml",
                           P.platform_xml(1, 3 * max(KS), RATE, RATE),
                           P.safety_xml({f"A{i}": sil for i in range(1, k + 1)}, "random_hw",
                                        RISK),
                           P.constraints_xml(f"chain{k}", 1000), problem_name=f"chain{k}")


def mp3_problem() -> tuple[Path, str]:
    import derive_sdf3
    d = derive_sdf3.derive()
    return P.write_problem("c6_mp3decoder", [d["file"]], d["wcet"], P.platform_xml(1, 2, RATE, RATE),
                           P.safety_xml({d["protected"]: 2}, "random_hw", RISK),
                           P.constraints_xml("mp3decoder", 10 ** 9),
                           problem_name="mp3decoder"), d["protected"]


def mp3_design():
    """The mp3decoder with its protected actor's duplex standby (cold): the
    owner's firing copies on card 1, the spare's on card 2, everything else
    on the io card (slot 0), every core at SIL 2 (the detector's). The
    static order of a card in a combined scenario is a topological order of
    that scenario's unfolded graph restricted to the copies that fire there:
    the application scenarios unfold into different copies, so no single
    base order fits them all."""
    from safesadf.design import CoreConfig, Design, PatternChoice
    from safesadf.model.hsdf import unfold
    from safesadf.patterns.modes import compose
    prob, protected = mp3_problem()
    p, sup = problem_of(str(prob))
    app = p.applications[0]
    succ: dict[str, set[str]] = {}
    parent: dict[str, str] = {}
    role: dict[str, str] = {}
    for sc in app.scenarios:
        s = sup.scenario(app.name, sc)
        choice = {a: "none" for a in s.applicable}
        choice[protected] = "duplex_standby"
        for (actor, _pattern, r), node in s.role_nodes.items():
            if actor == protected and _pattern == "duplex_standby":
                role[node] = r
        h = unfold(s.active_graph(choice))
        for n in h.nodes:
            succ.setdefault(n.name, set())
            parent[n.name] = n.parent
        for e in h.edges:
            if e.tokens == 0 and e.src != e.dst:
                succ[e.src].add(e.dst)
    slot_of = {protected: 1, **{n: 2 for n, r in role.items() if r == "backup"}}
    binding = {f"{app.name}.{n}": slot_of.get(parent[n], 0) for n in succ}
    pats = {f"{app.name}.{a}": PatternChoice("none") for a in app.actor_names}
    pats[f"{app.name}.{protected}"] = PatternChoice("duplex_standby", "cold")
    health = compose(p, pats, binding, superposition=sup)
    scenarios = {}
    for hs in health.scenarios:
        g = health.graphs[app.name][hs.app_scenarios[app.name]]
        fires = set(health.firing_copies(hs.name))
        orders: dict[int, list[str]] = {}
        for n in _topological(g):
            q = f"{app.name}.{n}"
            if q in fires:
                orders.setdefault(binding[q], []).append(q)
        scenarios[hs.name] = {s: tuple(o) for s, o in sorted(orders.items())}
    used = {s for o in scenarios.values() for s in o}
    cores = {s: CoreConfig("default", 2) for s in sorted(used)}
    return prob, Design(pats, cores, scenarios, problem=p.name)


def _topological(g) -> list[str]:
    """The nodes of an unfolded graph in an order that respects every edge
    without initial tokens."""
    succ: dict[str, list[str]] = {n.name: [] for n in g.nodes}
    indeg = {n.name: 0 for n in g.nodes}
    for e in g.edges:
        if e.tokens == 0 and e.src != e.dst:
            succ[e.src].append(e.dst)
            indeg[e.dst] += 1
    order, ready = [], [n.name for n in g.nodes if indeg[n.name] == 0]
    while ready:
        n = ready.pop(0)
        order.append(n)
        for d in succ[n]:
            indeg[d] -= 1
            if indeg[d] == 0:
                ready.append(d)
    if len(order) != len(indeg):
        raise ValueError(f"{g.name}: a cycle without initial tokens")
    return order


def chain_binding(act, layout: str) -> dict[str, int]:
    b = {n: 0 for n in act.nodes if n in ("Src", "K") or act.role[n][1] not in CHANNEL_ROLES}
    if layout == "own":
        for i, n in enumerate((n for n in act.nodes if n not in b), start=1):
            b[n] = i
        return b
    slot = {"owner": 1, "backup": 2, "replica_2": 2, "replica_3": 3}
    for n in act.nodes:
        if n not in b:
            b[n] = slot[act.role[n][1]]
    return b


def c6_tasks() -> Iterator[dict]:
    yield {"model": "case_study", "pattern": "reference", "layout": "reference", "k": 2}
    yield {"model": "mp3decoder", "pattern": "duplex_standby", "layout": "io", "k": 1}
    for pattern in PATTERNS:
        for layout in LAYOUTS:
            for k in KS:
                yield {"model": "chain", "pattern": pattern, "layout": layout, "k": k}


def _rel(found: float, exact: Fraction) -> float:
    return abs(found - float(exact)) / float(exact) if exact else abs(found)


def _design(task):
    from safesadf.design import Design
    if task["model"] == "case_study":
        prob = paths.SAFESADF / "data" / "case_study" / "case_study.yaml"
        return prob, Design.load(prob.parent / "uav.design.json")
    if task["model"] == "mp3decoder":
        return mp3_design()
    pattern, k = task["pattern"], int(task["k"])
    prob = chain_problem(pattern, k)
    actors = [f"A{i}" for i in range(1, k + 1)]
    act = active(prob, f"chain{k}", {"Src": "none", "K": "none", **{a: pattern for a in actors}})
    base = topological_base(act, chain_binding(act, task["layout"]))
    pats = {"Src": ("none", "default"), "K": ("none", "default"),
            **{a: (pattern, PATTERNS[pattern][0]) for a in actors}}
    return prob, build(prob, act, pats, base)


def _run_c6(task) -> dict:
    from safesadf.evaluate.analysis import analyse
    from safesadf.evaluate.risk import risk
    prob, design = _design(task)
    p, sup = problem_of(str(prob))
    back = sdf3()
    calls0 = back.calls
    t0 = time.perf_counter()
    a = analyse(p, design, back.backend, sup, with_risk=False)
    t1 = time.perf_counter()
    r = risk(p, design, a.timing)
    t2 = time.perf_counter()
    a = replace(a, risk=r)
    where = RUNS / "c6" / f"{task['model']}_{task['pattern']}_{task['layout']}_{task['k']}"
    where.mkdir(parents=True, exist_ok=True)
    design.save(where / "design.json")
    a.save(where / "evaluation.json")
    v = checker().check(prob, where / "design.json", where / "evaluation.json",
                        where / "check.json")
    fig = v.get("figures", {})
    t = a.timing
    apps = sorted(x for g in t.groups for x in g.applications)
    rel_p = max((_rel(t.period(x), Fraction(fig["period"][x])) for x in apps
                 if x in fig.get("period", {})), default="")
    rel_m = max((_rel(val, Fraction(fig["mode_periods"][x][m]))
                 for x in apps for m, val in t.mode_periods(x).items()
                 if m in fig.get("mode_periods", {}).get(x, {})
                 and Fraction(fig["mode_periods"][x][m]) > 0), default="")
    rel_l = max((_rel(val, Fraction(fig["latency"][x][u]))
                 for x in apps for u, val in t.latency(x).items()
                 if u in fig.get("latency", {}).get(x, {})), default="")
    health = t.health
    modes = {n.split("__")[0] for n in health.names}
    return {"actors": len(design.patterns),
            "nodes": len({n for s in design.scenarios for n in design.binding(s)}),
            "units": len(design.cores), "scenarios": len(health.names),
            "health_modes": len(modes), "sdf3_calls": back.calls - calls0,
            "analysis_s": round(t1 - t0, 4), "risk_s": round(t2 - t1, 4),
            "check_s": v.get("seconds", ""), "check_records": v.get("records", 0),
            "max_rel_period": rel_p, "max_rel_mode_period": rel_m, "max_rel_latency": rel_l,
            "period_exact": {x: str(Fraction(fig["period"][x])) for x in apps
                             if x in fig.get("period", {})},
            "pfh": r.pfh, "pfh_checker": fig.get("risk", {}).get("pfh", ""),
            "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else [])}


def c6() -> int:
    """C6: scenarios and analysis time against protected actors and units."""
    table = Table(paths.CONF_RESULTS / "c6_scaling.csv", ["model", "pattern", "layout", "k"],
                  C6_FIELDS)
    return run_all(table, c6_tasks(), _run_c6)

