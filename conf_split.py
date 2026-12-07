"""C4, the PFH of two designs split by fault unit and by application.

The published design of the case study and the safest design that dominates
it (same cost, lower PFH), each at the case study's own risk parameters
(`SafeSADF/data/case_study/safety.xml`), in two readings:

- `none`: no process safety time (no late unit);
- `pst50`: PST 50 ms under the rule of `conf_dropped.py` (a loss after which
  a scenario of `uav` has no output counts as late), that is the units whose
  exact latency exceeds 50 or whose loss leaves a scenario without output.

Rows (`case_split.csv`), one per design and reading: for each application
the parts of its PFH by the state a dangerous failure leaves from and, out of
`nominal`, by cause and fault unit (`conf_extra.split_pfh`, which recomputes
the causes from the tool's public risk functions and requires them to add up
to the chain's rate out of `nominal` and the parts to the chain's figure). The
unit of a part is the fault unit whose failure is the first dangerous event
(the unit of an undetected failure or of a late takeover); a second failure
out of `takeover_<unit>`, `post_<unit>` or `latent_<unit>` is attributed to
that unit, listed separately. A row counts when the independent checker
passes the design, and, given the same late units, its PFH per application
equals the sum of the parts (relative 1e-9).

Which designs: the published design is the anchor's binding with TMR for
both actors; the safest dominating design has the cost of the published
design (the least of the set) and the least PFH at PST 50 under the rule
among the designs of that cost.
"""
from __future__ import annotations

import csv
import functools
import json
import re
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

import conf_case as C
import conf_dropped as D
import paths
from conf_extra import split_pfh
from conf_library import analyse_and_check
from designs import problem_of
from harness import Table, checker, run_all

RUNS = paths.RUNS / "conf" / "case_split"
APP = D.APP
APPS = ("uav", "video")
READINGS = ("none", "pst50")
PST = "50"
FIELDS = list(C.DESIGN_KEY) + ["cards", "late", "parts", "pfh_apps", "pfh_apps_checker", "pfh",
                               "pfh_checker", "check_ok", "check_failed", "validated_by",
                               "risk_s", "check_s"]
KEY = ["design_role", "reading"]
UNIT = re.compile(r"_(f\d+)$")


def _read(name: str) -> list[dict[str, str]]:
    with (paths.CONF_RESULTS / name).open(newline="") as f:
        return list(csv.DictReader(f))


def _key(r: Mapping[str, str]) -> tuple:
    return tuple(r[k] for k in C.DESIGN_KEY)


def selection() -> dict[str, dict[str, str]]:
    """Role -> key of the design, from the stored C4 rows."""
    designs = {_key(r): r for r in _read("c4_designs.csv") if r["status"] == "design"}
    anchor = {r["problem"]: r for r in _read("c4_anchor.csv")}["c4"]["binding_in_c4"]
    ref = [r for r in designs.values() if r["pattern_avoid"] == C.PATTERNS["tmr"]
           and r["pattern_stab"] == C.PATTERNS["tmr"] and r["binding"] == anchor]
    if len(ref) != 1:
        raise SystemExit("case_split: the published design is not one design of C4")
    ref = ref[0]
    dropped = {_key(r): r for r in _read("c4_dropped.csv")}
    risk = {_key(r) + (r["pst_level"],): r for r in _read("c4_risk.csv")}
    strict = {_key(r) + (r["pst_level"],): r for r in _read("c4_dropped_risk.csv")}

    def pfh_at_fifty(r: Mapping[str, str]) -> float:
        """C4's figure at PST 50 under the rule (the level's late units
        come from C4's rows, or from the rule's rows where the rule adds)."""
        k = _key(r)
        if not json.loads(dropped[k]["late_rule"])[PST]:
            return float(r["pfh"])
        if k + (PST,) in strict:
            return float(strict[k + (PST,)]["pfh"])
        for level in ("50", "75", "100"):
            if k + (level,) in risk:
                return float(risk[k + (level,)]["pfh"])
        raise SystemExit(f"case_split: no figure at PST 50 for {k}")

    same = [r for r in designs.values() if r["cost_total"] == ref["cost_total"]
            and _key(r) != _key(ref)]
    best = min(same, key=lambda r: (pfh_at_fifty(r), r["binding"]))
    return {"published": {k: ref[k] for k in C.DESIGN_KEY},
            "safest_dominating": {k: best[k] for k in C.DESIGN_KEY}}


@functools.lru_cache(maxsize=None)
def _analysis(role: str, key: tuple):
    """One analysis and check of a design, shared by its readings."""
    task = dict(zip(C.DESIGN_KEY, key))
    prob = C.problem()
    design = D._design(task)
    res = analyse_and_check(prob, design, RUNS / role, with_risk=True)
    return prob, design, res


def unit_of(source: str, unit: str) -> tuple[str, str]:
    """The fault unit a part belongs to and why: the unit of the first
    dangerous event out of `nominal`, or the unit whose loss started the
    state a second failure leaves from."""
    if source == "nominal":
        return unit, "first"
    m = UNIT.search(source)
    if not m:
        raise ValueError(f"state {source!r} has no fault unit")
    return m.group(1), "second"


def _run(task: Mapping[str, str]) -> dict:
    sel = selection()[task["design_role"]]
    key = tuple(sel[k] for k in C.DESIGN_KEY)
    prob, design, res = _analysis(task["design_role"], key)
    p, _ = problem_of(str(prob))
    drop = next(r for r in _read("c4_dropped.csv") if _key(r) == key)
    late = {APP: json.loads(drop["late_rule"])[PST] if task["reading"] == "pst50" else []}
    t0 = time.perf_counter()
    parts, apps = {}, {}
    for app in APPS:
        rows = split_pfh(prob, res["analysis"], app, late.get(app, []))
        parts[app] = [{**r, "attributed": unit_of(r["source"], r["unit"])[0],
                       "order": unit_of(r["source"], r["unit"])[1]} for r in rows]
        apps[app] = sum(r["pfh_part"] for r in rows)
    risk_s = round(time.perf_counter() - t0, 4)
    work = RUNS / task["design_role"]
    forced = task["reading"] == "pst50"
    # with late units given the evaluation file (derived without them) is not passed
    v = checker().check(prob, work / "design.json", None if forced else work / "evaluation.json",
                        work / f"check_{task['reading']}.json", late=late if forced else None)
    fig = v.get("figures", {}).get("risk", {})
    chk = {a: x["pfh"] for a, x in fig.get("applications", {}).items()}
    ok = bool(v.get("ok")) and set(chk) >= set(APPS) and all(
        abs(apps[a] - chk[a]) <= 1e-9 * apps[a] for a in APPS)
    return {**sel, "cards": len(res["analysis"].memory), "late": json.dumps(late[APP]),
            "parts": json.dumps(parts), "pfh_apps": json.dumps(apps),
            "pfh_apps_checker": json.dumps(chk), "pfh": sum(apps.values()),
            "pfh_checker": fig.get("pfh", ""), "check_ok": bool(v.get("ok")),
            "check_failed": json.dumps(v.get("failed", [])
                                       + ([v["error"]] if "error" in v else [])),
            "validated_by": "sum_equals_checker" if ok else "FAILED", "risk_s": risk_s,
            "check_s": v.get("seconds", "")}


def _tasks() -> Iterator[dict]:
    for role in selection():
        for reading in READINGS:
            yield {"design_role": role, "reading": reading}


def case_split() -> int:
    C.problem()
    table = Table(paths.CONF_RESULTS / "case_split.csv", KEY, FIELDS)
    return run_all(table, _tasks(), _run, quiet=True)
