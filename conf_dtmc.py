"""C5: the two-layer risk figure against one stochastic model.

SafeSADF's risk figure has two layers: the worst-case timing of each health
mode decides whether a takeover meets the process safety time, and a
continuous-time Markov chain over the health modes gives the probability of
a dangerous failure. C5 compares it with one discrete-time Markov chain that
holds timing and failures together, at the granularity of an iteration
(`dtmc.py`), on SafeSADF's risk example (SafeSADF/data/risk: the chain
Src -> P -> K, P protected by the duplex standby, the io layout): the cold
duplex with its spare's core in mode `default` (latency 43) and `slow` (78)
against a process safety time of 50, and the hot duplex (14).

Settings: `iec`, the example's own parameters (mission time 87,600 h, proof
tests every 8,760 h, mean time to restoration 8 h); `none`, the same without
repair and proof tests.

Tables:

- c5_two_layer.csv (design, setting): SafeSADF's figure, analysed with SDF3
  and recomputed by the independent checker.
- c5_prism.csv (design, setting, lambda_tau): the chain of dtmc.py solved by
  PRISM at the accelerated points whose number of steps it can iterate.
- c5_dtmc.csv (design, setting, lambda_tau): the chain solved exactly. Step
  length tau: near one nominal iteration in ms (`realistic`) or near
  lambda_channel * tau = the grid value (accelerated), the nearest that
  makes the proof-test interval (iec) or the mission (none) a whole number
  of steps.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import paths
import problems as P
import dtmc as D
from conf_library import analyse_and_check, io_layout, spare_slots
from designs import active, build, topological_base
from harness import Table, run_all

RUNS = paths.RUNS / "conf" / "c5"
PRISM = paths.ROOT / "build" / "prism" / "bin" / "prism"
PRISM_VERSION = "4.8"

DESIGNS = {"cold_default": ("cold", "default"), "cold_slow": ("cold", "slow"),
           "hot_default": ("hot", "default")}
SETTINGS = ("iec", "none")
MISSION = 87600                 # h, SafeSADF/data/risk/safety.xml
PROOF_TEST = 8760               # h, idem (iec only)
PST = 50                        # SafeSADF/data/risk/desConst.xml
CHANNEL_RATE = Decimal("5e-6")  # per hour, SafeSADF/data/risk/platform.xml
TIME_UNITS_PER_H = 3_600_000   # realistic: the WCETs in ms
GRID = {"none": ("realistic", "1e-10", "1e-8", "1e-6", "1e-4", "1e-3", "1e-2"),
        "iec": ("realistic", "1e-10", "1e-8", "1e-6", "5e-6")}
FORWARD_MAX = 100_000           # steps up to which forward iteration checks squaring
PRISM_MAX = 50_000_000          # steps up to which PRISM iterates
PRISM_TOL = Decimal("1e-6")     # relative agreement required of PRISM


# ---------------------------------------------------------------------------
# Two-layer figure
# ---------------------------------------------------------------------------
def problem(setting: str) -> Path:
    """`iec`: SafeSADF's risk example as it is; `none`: the same files with
    repair and proof tests removed from <risk>."""
    data = P.DATA / "risk"
    if setting == "iec":
        return data / "chain.yaml"
    safety = (data / "safety.xml").read_text()
    stripped = re.sub(r'\s+(repair_time|proof_test_interval)="[^"]*"', "", safety)
    if stripped.count("repair_time") or stripped.count("proof_test_interval=") or stripped == safety:
        raise SystemExit("c5: cannot remove repair and proof tests from data/risk/safety.xml")
    stripped = stripped.replace(
        "<risk ", "<!-- C5 setting `none`: repair_time and proof_test_interval removed -->\n  <risk ")
    return P.write_problem("c5_none", [P.DATA / "library" / "chain.sdf.xml"], data / "WCETs.xml",
                           (data / "platform.xml").read_text(), stripped,
                           (data / "desConst.xml").read_text(), problem_name="chain")


def design_of(prob: Path, variant: str, mode: str):
    act = active(prob, "chain", {"Src": "none", "P": "duplex_standby", "K": "none"})
    binding = io_layout(act)
    return build(prob, act, {"Src": ("none", "default"), "P": ("duplex_standby", variant),
                             "K": ("none", "default")}, topological_base(act, binding),
                 {s: mode for s in spare_slots(act, binding)})


TWO_LAYER_FIELDS = ["variant", "spare_mode", "mode_periods_exact", "latency_exact", "late",
                    "pfh", "unsafe", "safe", "pfh_checker", "unsafe_checker", "safe_checker",
                    "error_bound_checker", "check_ok", "check_failed", "analysis_s", "check_s"]


def _run_two_layer(task) -> dict:
    variant, mode = DESIGNS[task["design"]]
    prob = problem(task["setting"])
    res = analyse_and_check(prob, design_of(prob, variant, mode),
                            RUNS / "two_layer" / f"{task['design']}_{task['setting']}",
                            with_risk=True)
    a, v = res["analysis"], res["verdict"]
    fig = v.get("figures", {})
    risk = fig.get("risk", {})
    app = risk.get("applications", {}).get("chain", {})
    x = a.risk.applications["chain"]
    return {"variant": variant, "spare_mode": mode,
            "mode_periods_exact": {m: str(Fraction(y)) for m, y in
                                   fig.get("mode_periods", {}).get("chain", {}).items()},
            "latency_exact": {u: str(Fraction(y)) for u, y in
                              fig.get("latency", {}).get("chain", {}).items()},
            "late": sorted(a.timing.late("chain")), "pfh": a.risk.pfh, "unsafe": x.unsafe,
            "safe": x.safe, "pfh_checker": risk.get("pfh", ""),
            "unsafe_checker": app.get("unsafe", ""), "safe_checker": app.get("safe", ""),
            "error_bound_checker": app.get("error_bound", ""), "check_ok": bool(v.get("ok")),
            "check_failed": v.get("failed", []) + ([v["error"]] if "error" in v else []),
            "analysis_s": res["analysis_s"], "check_s": v.get("seconds", "")}


# ---------------------------------------------------------------------------
# Step length and mission in steps
# ---------------------------------------------------------------------------
def schedule(design: str, setting: str, point: str) -> dict:
    """tau (h), the number of steps of the mission and the proof-test steps.
    The target step is one nominal iteration in ms (`realistic`) or
    lambda_channel * tau = point; tau is then the nearest step that makes
    the proof-test interval (iec) or the mission (none) a whole number of
    steps."""
    variant, mode = DESIGNS[design]
    if point == "realistic":
        target = D.plain_period(variant, mode) / TIME_UNITS_PER_H
    else:
        target = Fraction(point) / Fraction(CHANNEL_RATE)
    if setting == "iec":
        n1 = round(PROOF_TEST / target)
        tau_f, steps = Fraction(PROOF_TEST, n1), n1 * (MISSION // PROOF_TEST)
        tests = D.test_steps(steps, Fraction(n1))
    else:
        steps = round(MISSION / target)
        tau_f, tests = Fraction(MISSION, steps), []
    return {"tau": Decimal(tau_f.numerator) / Decimal(tau_f.denominator), "steps": steps,
            "tests": tests}


def _params(design: str, setting: str, tau: Decimal) -> D.Params:
    variant, mode = DESIGNS[design]
    return D.Params(variant, mode, setting, tau, pst=PST)


def _sig(x: Decimal, digits: int = 30) -> str:
    return format(x, f".{digits - 1}e")


# ---------------------------------------------------------------------------
# PRISM
# ---------------------------------------------------------------------------
def _prism(args: list[str], where: Path) -> str:
    r = subprocess.run([str(PRISM), *args], cwd=where, capture_output=True, text=True,
                       timeout=3600)
    if r.returncode != 0 or "Error" in r.stdout:
        raise RuntimeError(f"PRISM failed in {where}: {r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r.stdout


def prism_unsafe(c: D.Chain, steps: int, tests: list[int], where: Path) -> tuple[Decimal, str]:
    """PRISM's probability of `unsafe` after `steps` steps. Without proof
    tests: P=? [F<=steps "unsafe"]. With them: transient probabilities phase
    by phase (PRISM's explicit engine), each phase from the distribution of
    the last with its latent mass moved to `safe` (the proof test)."""
    where.mkdir(parents=True, exist_ok=True)
    (where / "model.pm").write_text(D.prism_model(c))
    unsafe = [i for i, (s, _) in enumerate(c.states) if s == D.UNSAFE]
    if not tests:
        (where / "unsafe.props").write_text(f'P=? [ F<={steps} "unsafe" ]\n')
        out = _prism(["-ex", "model.pm", "unsafe.props"], where)
        m = re.search(r"^Result: (\S+)", out, re.M)
        if not m:
            raise RuntimeError(f"PRISM gave no result in {where}")
        return Decimal(m.group(1)), "bounded_until"
    dist = [Decimal(0)] * c.size
    dist[c.index[(D.NOM, D.INITIAL)]] = Decimal(1)
    safe = c.index[(D.SAFE, None)]
    for k, (length, test) in enumerate(D._phases(steps, tests)):
        (where / "init.txt").write_text("".join(f"{p}\n" for p in dist))
        _prism(["-ex", "model.pm", "-tr", str(length), "-importinitdist", "init.txt",
                "-exporttransient", "tr.txt"], where)
        dist = [Decimal(0)] * c.size
        for line in (where / "tr.txt").read_text().split():
            i, p = line.split("=")
            dist[int(i)] = Decimal(p)
        if test:
            for i, (s, _) in enumerate(c.states):
                if s == D.LAT2:
                    dist[safe] += dist[i]
                    dist[i] = Decimal(0)
    return sum((dist[i] for i in unsafe), Decimal(0)), "transient_phases"


PRISM_FIELDS = ["steps", "method", "prism_unsafe", "dtmc_unsafe", "rel_diff", "agrees",
                "prism_version", "prism_s"]


def _run_prism(task) -> dict:
    sch = schedule(task["design"], task["setting"], task["lambda_tau"])
    c = D.build(_params(task["design"], task["setting"], sch["tau"]))
    exact = D.solve(c, sch["steps"], sch["tests"]).unsafe
    t0 = time.perf_counter()
    where = RUNS / "prism" / f"{task['design']}_{task['setting']}_{task['lambda_tau']}"
    pu, method = prism_unsafe(c, sch["steps"], sch["tests"], where)
    secs = time.perf_counter() - t0
    rel = abs(pu - exact) / exact
    return {"steps": sch["steps"], "method": method, "prism_unsafe": str(pu),
            "dtmc_unsafe": _sig(exact), "rel_diff": format(rel, ".3e"),
            "agrees": rel <= PRISM_TOL, "prism_version": PRISM_VERSION,
            "prism_s": round(secs, 3)}


# ---------------------------------------------------------------------------
# The single model
# ---------------------------------------------------------------------------
DTMC_FIELDS = ["variant", "spare_mode", "tau_h", "lambda_tau_actual", "steps", "proof_tests",
               "states", "periods_exact", "latency_tool_def", "gaps", "late", "unsafe", "safe",
               "pfh", "error_bound", "products", "forward_unsafe", "forward_agrees",
               "prism_rel_diff", "validated_by", "build_s", "solve_s"]


def _run_dtmc(task) -> dict:
    design, setting, point = task["design"], task["setting"], task["lambda_tau"]
    variant, mode = DESIGNS[design]
    sch = schedule(design, setting, point)
    t0 = time.perf_counter()
    c = D.build(_params(design, setting, sch["tau"]))
    t_build = time.perf_counter() - t0
    t0 = time.perf_counter()
    sol = D.solve(c, sch["steps"], sch["tests"])
    t_solve = time.perf_counter() - t0
    fwd, agrees = "", ""
    if sch["steps"] <= FORWARD_MAX:
        f = D.forward(c, sch["steps"], sch["tests"])
        fwd = _sig(f.unsafe)
        agrees = abs(f.unsafe - sol.unsafe) <= f.error_bound + sol.error_bound
    prism = json.loads(task["prism"]) if task.get("prism") else None
    if prism is not None and prism["agrees"] != "True":
        raise SystemExit(f"c5: PRISM disagrees at {design} {setting} {point}: {prism}")
    validated = "prism" if prism else "exact"
    if agrees is False:
        raise SystemExit(f"c5: forward iteration disagrees at {design} {setting} {point}")
    gaps = {s: sorted(str(g) for g in x) for s, x in sorted(c.gaps.items())}
    return {"variant": variant, "spare_mode": mode, "tau_h": str(sch["tau"]),
            "lambda_tau_actual": format(CHANNEL_RATE * sch["tau"], ".6e"),
            "steps": sch["steps"], "proof_tests": len(sch["tests"]), "states": c.size,
            "periods_exact": {k: str(v) for k, v in D.plain_periods(variant, mode).items()},
            "latency_tool_def": str(D.tool_latency(variant, mode)), "gaps": gaps,
            "late": sorted(s for s, x in c.gaps.items() if max(x) > PST),
            "unsafe": _sig(sol.unsafe), "safe": _sig(sol.safe),
            "pfh": _sig(sol.unsafe / MISSION), "error_bound": format(sol.error_bound, ".1e"),
            "products": sol.depth, "forward_unsafe": fwd, "forward_agrees": agrees,
            "prism_rel_diff": prism["rel_diff"] if prism else "", "validated_by": validated,
            "build_s": round(t_build, 4), "solve_s": round(t_solve, 4)}


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
def _points():
    for setting in SETTINGS:
        for design in DESIGNS:
            for point in GRID[setting]:
                yield design, setting, point


def c5() -> int:
    """C5: the two-layer rows, PRISM at the accelerated points it can
    iterate, then the single model at every point of the grid. Sequential:
    the rows record solve times."""
    if not PRISM.exists():
        raise SystemExit(f"c5: PRISM {PRISM_VERSION} not found at build/prism (README.md)")
    two = Table(paths.CONF_RESULTS / "c5_two_layer.csv", ["design", "setting"], TWO_LAYER_FIELDS)
    for s in SETTINGS:
        problem(s)
    n = run_all(two, ({"design": d, "setting": s} for s in SETTINGS for d in DESIGNS),
                _run_two_layer)
    prism = Table(paths.CONF_RESULTS / "c5_prism.csv", ["design", "setting", "lambda_tau"],
                  PRISM_FIELDS)
    ptasks = [{"design": d, "setting": s, "lambda_tau": p} for d, s, p in _points()
              if p != "realistic" and schedule(d, s, p)["steps"] <= PRISM_MAX]
    n += run_all(prism, ptasks, _run_prism)
    checked = {(r["design"], r["setting"], r["lambda_tau"]): r for r in prism.rows()}
    dtable = Table(paths.CONF_RESULTS / "c5_dtmc.csv", ["design", "setting", "lambda_tau"],
                   DTMC_FIELDS)
    dtasks = [{"design": d, "setting": s, "lambda_tau": p,
               "prism": json.dumps(checked[(d, s, p)]) if (d, s, p) in checked else ""}
              for d, s, p in _points()]
    return n + run_all(dtable, dtasks, _run_dtmc)
