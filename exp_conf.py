"""Experiments of the conference paper: results in `results/conf/`.

S0, the duplex standby model. A source `Src`, a primary channel `P`, a
backup channel `B`, a detector `D` and a sink `K` share one core; execution
times 1, 10, 10, 2 and 1, and 25 for the backup's takeover iteration
(start-up, state restore and the computation). All times are illustrative
(PARAMETERS.md). Three models:

| model | scenarios | state machine | guaranteed throughput (by hand) |
|---|---|---|---|
| `hot` | `normal`: P and B always fire | normal forever | 1/24 = 1/(1+10+10+2+1) |
| `cold` | `normal` (P), `takeover` (B at 25), `active` (B) | single fault: normal any number of times, one takeover, then active forever | 1/14 = 1/(1+10+2+1) |
| `cold_unrestricted` | as `cold` | takeovers may repeat without limit | 1/29 = 1/(1+25+2+1) |

Each model is built twice, by different code:

- by SafeSADF (`safesadf.evaluate.bag.build`: the static-order cycle of the
  core with its persistent token, added by the tool) and analysed by SDF3
  through `Evaluator.timing`;
- here, as plain data for SafeSADF's exact max-plus analysis
  (`safesadf.check.maxplus`, which imports nothing from the rest of the
  tool): one chain per scenario through the actors in their static order,
  closed by a channel with one token that persists across scenarios.

The row is validated by the exact analysis (`validated_by=exact`): SDF3's
throughput and every period must lie within SDF3's tolerance of the exact
value. The model is not a design of a problem, so the checker does not
apply.
"""
from __future__ import annotations

from fractions import Fraction

import paths
from harness import Table, run_all

TIME = {"Src": 1, "P": 10, "B": 10, "D": 2, "K": 1}     # illustrative
TAKEOVER = 25                                           # illustrative
ORDER = ["Src", "P", "B", "D", "K"]                     # static order on the core

NORMAL = {a: TIME[a] for a in ("Src", "P", "D", "K")}            # the backup is off
TAKEOVER_SC = {"Src": 1, "B": TAKEOVER, "D": 2, "K": 1}
ACTIVE = {a: TIME[a] for a in ("Src", "B", "D", "K")}             # the primary is lost
COLD = {"normal": NORMAL, "takeover": TAKEOVER_SC, "active": ACTIVE}

MODELS = {  # model -> (scenario -> {actor: time}, scenario successors, initial, hand value)
    "hot": ({"normal": {a: TIME[a] for a in ORDER}}, {"normal": ["normal"]}, "normal",
            Fraction(1, 24)),
    "cold": (COLD, {"normal": ["normal", "takeover"], "takeover": ["active"],
                    "active": ["active"]}, "normal", Fraction(1, 14)),
    "cold_unrestricted": (COLD, {"normal": ["normal", "takeover"],
                                 "takeover": ["active", "takeover"],
                                 "active": ["active", "normal"]}, "normal", Fraction(1, 29)),
}
S0_FIELDS = ["scenarios", "throughput_sdf3", "throughput_exact", "period_sdf3",
             "period_exact", "expected_throughput", "validated_by", "sdf3_agrees",
             "matches_expected"]


def _tool_model(name: str):
    """The model built by SafeSADF: data channels of the duplex, every actor
    of a scenario on core `c0` in the static order ORDER."""
    from safesadf.evaluate.bag import AppChannel, MappedScenario, build
    scenarios, successors, initial, _ = MODELS[name]
    scen = []
    for s in successors:
        times = scenarios[s]
        chans = [AppChannel(u, v) for u, v in (("Src", "P"), ("Src", "B"), ("P", "D"),
                                               ("B", "D"), ("D", "K"))
                 if u in times and v in times]
        scen.append(MappedScenario(s, times, chans, {"c0": [a for a in ORDER if a in times]}))
    return build(f"s0_{name}", scen, successors, initial=initial, detector="D")


def _plain_model(name: str) -> dict:
    """The same model as plain data for the exact analysis, written here:
    the chain of the scenario's actors in static order, closed by one
    persistent token `core`."""
    times, successors, initial, _ = MODELS[name]
    scenarios = {}
    for s in successors:
        chain = [a for a in ORDER if a in times[s]]
        chans = [{"src": u, "dst": v} for u, v in zip(chain, chain[1:])]
        chans.append({"src": chain[-1], "dst": chain[0], "tokens": ["core"]})
        scenarios[s] = {"actors": dict(times[s]), "channels": chans}
    return {"scenarios": scenarios,
            "states": {s: {"scenario": s, "next": list(n)} for s, n in successors.items()},
            "initial": initial}


def _close(value: float, exact: Fraction, rel_tol: float) -> bool:
    return abs(value - float(exact)) <= rel_tol * float(exact)


def _run_s0(task) -> dict:
    from safesadf.check import maxplus
    from safesadf.evaluate.evaluator import Evaluator
    from safesadf.evaluate.sdf3_backend import Sdf3Backend
    name = task["model"]
    backend = Sdf3Backend()
    timing = Evaluator(backend).timing(_tool_model(name))
    plain = _plain_model(name)
    thr = maxplus.throughput(plain)
    per = {s: maxplus.period(plain, s) for s in plain["scenarios"]}
    agrees = (_close(timing.throughput, thr, backend.rel_tol)
              and set(timing.period) == set(per)
              and all(_close(timing.period[s], per[s], backend.rel_tol) for s in per))
    expected = MODELS[name][3]
    return {"scenarios": sorted(per), "throughput_sdf3": timing.throughput,
            "throughput_exact": thr, "period_sdf3": dict(timing.period),
            "period_exact": {s: str(v) for s, v in per.items()},
            "expected_throughput": expected, "validated_by": "exact",
            "sdf3_agrees": agrees, "matches_expected": thr == expected}


def s0() -> int:
    """S0: the duplex standby model, three fault hypotheses."""
    table = Table(paths.CONF_RESULTS / "s0_duplex.csv", ["model"], S0_FIELDS)
    return run_all(table, ({"model": m} for m in MODELS), _run_s0)


def _lazy(module: str, name: str):
    def run() -> int:
        import importlib
        return getattr(importlib.import_module(module), name)()
    return run


EXPERIMENTS = {
    "s0": ("duplex standby model: hot, cold, cold unrestricted (seconds)", s0),
    "c1a": ("pattern library on the reference chain, card layout (seconds)",
            _lazy("conf_library", "c1a")),
    "c1b": ("two protected actors, every binding onto 2 to 4 cards (minutes)",
            _lazy("conf_library", "c1b")),
    "c2": ("risk figure over the coverage, beta, rate and PST grid (minutes)",
           _lazy("conf_library", "c2")),
    "c3": ("risk figure against IEC 61508-6 closed forms (seconds)", _lazy("conf_iec", "c3")),
    "c4": ("UAV case study: pattern and mapping alternatives, risk at three PSTs (detached)",
           _lazy("conf_case", "c4")),
    "c5": ("two-layer risk figure against one stochastic model, PRISM check (minutes, alone)",
           _lazy("conf_dtmc", "c5")),
    "c6": ("cost of the analysis against protected actors and fault units (minutes)",
           _lazy("conf_scaling", "c6")),
    "risk_split": ("unprotected chain and the split of the PFH by source (seconds)",
                 _lazy("conf_extra", "risk_split")),
    "case_split": ("case study: the PFH of the published and the safest dominating design split "
                   "by fault unit and application (seconds)",
                   _lazy("conf_split", "case_split")),
    "peak_memory": ("peak memory of the largest models of C6 (about 10 min, detached)",
                _lazy("conf_extra", "peak_memory")),
    "wcet_sweep": ("cold against hot over eight random WCET tables (about 10 min, detached)",
                 _lazy("conf_extra", "wcet_sweep")),
    "ec2": ("execution check of the takeover latency (minutes, detached)",
            _lazy("conf_exec", "ec2")),
    "c4_dropped": ("case study: losses that leave a scenario without output, risk under "
                   "the rule (minutes, detached)", _lazy("conf_dropped", "c4_dropped")),
}
