"""C3: the risk figure against the closed forms of IEC 61508-6.

Two architectures protect `P` (SIL 3) in the reference chain `Src -> P -> K`:
2oo3 is the library's triple modular redundancy, 1oo2 the record of
inputs/conf/one_out_of_two.yaml (two identical channels and a masking
voter, IEC 61508-6, Figure B.6). Source, sink and voter are on the io card,
which IEC's group does not contain, so it does not fail; each channel has a
card of its own that fails at lambda_D. Per point of the grid of Tables B.10
to B.13 (`iec61508.grid`) the figure is computed with the proof-test
interval T1 and MTTR 8 h over one interval (mission T1) and over ten
(mission 10 T1), and compared with the closed form of `iec61508.py`
(`validated_by=closed_form`). Each point is a problem of its own, so the
independent checker recomputes every figure (`check_ok`).
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import iec61508
import paths
import problems as P
from conf_library import WORKERS, analyse_and_check, io_layout
from designs import active, build, topological_base
from harness import Table, run_all

ARCHS = {"1oo2": "one_out_of_two", "2oo3": "tmr_two_of_three"}
INTERVALS = (1, 10)
C3_FIELDS = ["lambda_t1", "pfh", "pfh_closed", "rel_dev", "unsafe", "safe", "pfh_checker",
             "validated_by", "check_ok", "check_failed", "analysis_s", "check_s"]


def point_problem(lam: float, dc: float, beta: float, t1: float, intervals: int) -> Path:
    cat = P.catalogue_with([P.CONF_INPUTS / "one_out_of_two.yaml"], "library_1oo2")
    risk = {"coverage": dc, "beta": beta, "beta_detected": beta / 2,
            "mission_time": intervals * t1, "repair_time": iec61508.MTTR,
            "proof_test_interval": t1}
    tag = f"l{lam!r}_dc{dc!r}_b{beta!r}_t{t1!r}_n{intervals}"
    return P.write_problem(f"iec/{tag}", [P.DATA / "library" / "chain.sdf.xml"],
                           P.CONF_INPUTS / "library_WCETs.xml",
                           P.platform_xml(1, 3, io_rate=0.0, channel_rate=lam),
                           P.safety_xml({"P": 3}, "random_hw", risk),
                           P.constraints_xml("chain", 1000), catalogue=cat,
                           problem_name="chain")


def c3_tasks() -> Iterator[dict]:
    for intervals in INTERVALS:
        for lam, dc, beta, t1 in iec61508.grid():
            for arch in ARCHS:
                yield {"arch": arch, "lambda_d": lam, "dc": dc, "beta": beta, "t1": t1,
                       "intervals": intervals}


def _run_c3(task) -> dict:
    arch, lam, dc, beta, t1, n = (task[k] for k in ("arch", "lambda_d", "dc", "beta", "t1",
                                                     "intervals"))
    prob = point_problem(lam, dc, beta, t1, n)
    pattern = ARCHS[arch]
    act = active(prob, "chain", {"Src": "none", "P": pattern, "K": "none"})
    design = build(prob, act, {"Src": ("none", "default"), "P": (pattern, "default"),
                               "K": ("none", "default")},
                   topological_base(act, io_layout(act)))
    res = analyse_and_check(prob, design, paths.TMP / "work" / "c3" / f"{arch}_{prob.parent.name}",
                            with_risk=True)
    r, v = res["analysis"].risk, res["verdict"]
    closed = iec61508.pfh(arch, lam, dc, beta, t1)
    fig = v.get("figures", {}).get("risk", {})
    return {"lambda_t1": lam * t1, "pfh": r.pfh, "pfh_closed": closed,
            "rel_dev": (r.pfh - closed) / closed, "unsafe": r.applications["chain"].unsafe,
            "safe": r.applications["chain"].safe, "pfh_checker": fig.get("pfh", ""),
            "validated_by": "closed_form", "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
            "analysis_s": res["analysis_s"], "check_s": v.get("seconds", "")}


def c3() -> int:
    """C3: 1oo2 and 2oo3 against IEC 61508-6 B.3.3.2.2 and B.3.3.2.5."""
    table = Table(paths.CONF_RESULTS / "c3_iec.csv",
                  ["arch", "lambda_d", "dc", "beta", "t1", "intervals"], C3_FIELDS)
    return run_all(table, c3_tasks(), _run_c3, workers=WORKERS, quiet=True)

