"""The single stochastic model of C5: one discrete-time Markov chain that
holds the timing of every iteration and the failures of the hardware.

SafeSADF's risk figure works in two layers: the worst-case timing of every
health mode (the takeover latency against the process safety time) decides
the transitions of a continuous-time Markov chain over the health modes. This
module models the same design in one layer, at the granularity of an
iteration, and is written here without code from SafeSADF's risk figure
(`evaluate/risk.py`, `check/risk.py`). The max-plus matrix of one iteration
of a scenario comes from SafeSADF's exact analysis
(`safesadf.check.maxplus.scenario_matrix`), on scenarios written here as
plain data.

The designs are those of SafeSADF/data/risk: the chain Src -> P -> K, P
protected by the duplex standby (backup B, detector D), Src, D and K on the
io card (unit f0, static order Src, D, K), P on channel card f1, B on
channel card f2; the spare's core in mode `default` or `slow`; variant
`cold` or `hot`. Execution times as SafeSADF/data/risk/WCETs.xml.

Semantics (one step is one iteration of length tau hours):

- Events. Every event of the two-layer model's rate split happens in a step
  independently with probability 1 - exp(-rate * tau): per unit, a detected
  failure and an undetected one (rates c*lambda and (1-c)*lambda, scaled by
  1-beta_D and 1-beta for the units of the common-cause group {f1, f2}); per
  group, a detected and an undetected common-cause failure (beta_D*c*lambda
  and beta*(1-c)*lambda, lambda of the group's units); and repair (1/MTTR)
  when the setting has one. The events of a step happen at independent
  uniform instants; they act in the order of their instants, each on the
  status that the earlier ones left.
- Statuses. NOM (every unit works), LOST (the next iteration is the
  iteration of the loss of P's card, its output is lost), TKO (the next
  iteration is the cold spare's takeover), POST (B delivers), LAT2 (B's card
  failed undetected), SAFE (stopped in the safe state), UNSAFE (a dangerous
  failure; absorbing).
- First failure, from NOM: an undetected failure of a unit that holds a node
  firing in nominal operation and driving the output (f0: Src, D, K; f1: P)
  is UNSAFE; of f2 (B: a spare, never driving the output) LAT2. A detected
  loss of f0 or f2 stops the application (no reaction covers it: SAFE). A
  detected loss of f1: the hot spare already has the result, so the output
  of this iteration is kept and the next is POST; the cold spare takes over
  after the iteration in which the loss is detected, whose output is lost.
  With delayed detection that is this iteration if the fault instant lies
  before P has completed in it (TKO next), else the next one (LOST next).
  A common-cause failure: SAFE if detected, UNSAFE if not.
- Second failure, in LOST, TKO, POST or LAT2: a failure of a unit that is
  still needed (f0 and f2 after the loss of f1, f0 and f1 in LAT2) is SAFE if
  detected and UNSAFE if not; so is a common-cause failure. Events of a unit
  that has failed already change nothing.
- Timing. Each step runs the iteration of the status it starts in (NOM and
  LAT2: the nominal scenario, LOST: the nominal one with its output lost,
  TKO: the takeover, POST: the post-fault scenario), from the token times of
  the previous step: the output instant of the iteration is the completion
  of K. A correct output that comes more than the process safety time after
  the previous correct one is a dangerous failure (UNSAFE): the interval
  without a correct output, measured on the iterations actually executed.
  SafeSADF's takeover latency (`tool_latency`) measures the same interval
  as lateness against the nominal output schedule up to the first
  post-fault output; the two are equal when the post-fault iteration is
  not slower than the nominal one, and the gap is smaller otherwise.
- Repair and proof tests. Repair (POST and SAFE to NOM) acts in POST and
  SAFE; a repaired POST goes on from its token times, a restarted SAFE from
  the initial tokens. A proof test after the step nearest every multiple of
  T1 moves LAT2 to SAFE (the loss of f2 stops the application), as the
  two-layer model.
- Approximation: every step lasts tau, also a takeover or a post-fault
  iteration that takes longer than the nominal one.
- State: the status and the token times relative to the last correct
  output. A token whose core does not fire is parked; its time is raised to
  that of the io core's token, below which it cannot delay its core's node
  (the node waits for Src on the io core, which starts after that token).

The chain is solved exactly up to the mission time by repeated squaring of
the step matrix in decimal arithmetic (`PREC` digits), with the proof tests
as a linking matrix (IEC 61508-6, B.5.2.1); `forward` iterates step by step
as a second method. Rounding is bounded in `solve`.
"""
from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext
from fractions import Fraction
from math import comb

PREC = 50
getcontext().prec = PREC

NOM, LOST, TKO, POST, LAT2, SAFE, UNSAFE = "NOM", "LOST", "TKO", "POST", "LAT2", "SAFE", "UNSAFE"
ABSORBING = (SAFE, UNSAFE)
EVENTS = ("f0d", "f0u", "f1d", "f1u", "f2d", "f2u", "gd", "gu", "rep")
FAULT = "FAULT"          # the reaction to the detected loss of f1
NEXT_PHASE = {LOST: TKO, TKO: POST}

# Execution times (SafeSADF/data/risk/WCETs.xml): illustrative.
TIMES = {"default": {"Src": 1, "P": 10, "D": 2, "K": 1, "B": 10, "takeover": 25},
         "slow": {"Src": 1, "P": 10, "D": 2, "K": 1, "B": 20, "takeover": 50}}
CORES = {"io": ("Src", "D", "K"), "c1": ("P",), "c2": ("B",)}


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------
def rule(status: str, event: str, setting: str) -> str | None:
    """The status after `event` in `status` (None: no effect)."""
    if status in ABSORBING and not (status == SAFE and event == "rep" and setting == "iec"):
        return None
    if event == "rep":
        return NOM if status in (POST, SAFE) and setting == "iec" else None
    if status == SAFE:
        return None
    unit, kind = event[:-1], event[-1]
    if unit == "g":
        return SAFE if kind == "d" else UNSAFE
    if status == NOM:
        if unit == "f1":
            return FAULT if kind == "d" else UNSAFE
        if unit == "f2":
            return SAFE if kind == "d" else LAT2
        return SAFE if kind == "d" else UNSAFE              # f0
    failed = "f2" if status == LAT2 else "f1"
    if unit == failed:
        return None
    return SAFE if kind == "d" else UNSAFE


# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
def scenario(variant: str, mode: str, which: str) -> dict:
    """The plain-data scenario of one iteration (safesadf.check.maxplus).
    `which`: nominal, takeover or post. Core tokens: io, c1, c2."""
    t = TIMES[mode]
    actors = {"Src": t["Src"], "D": t["D"], "K": t["K"]}
    chans = [{"src": "Src", "dst": "D"}, {"src": "D", "dst": "K"},
             {"src": "K", "dst": "Src", "tokens": ["io"]}]
    p_fires = which == "nominal"
    b_fires = which != "nominal" or variant == "hot"
    if p_fires:
        actors["P"] = t["P"]
        chans += [{"src": "Src", "dst": "P"}, {"src": "P", "dst": "D"},
                  {"src": "P", "dst": "P", "tokens": ["c1"]}]
    else:
        actors["park_c1"] = 0
        chans.append({"src": "park_c1", "dst": "park_c1", "tokens": ["c1"]})
    if b_fires:
        actors["B"] = t["takeover"] if which == "takeover" else t["B"]
        chans += [{"src": "Src", "dst": "B"}, {"src": "B", "dst": "D"},
                  {"src": "B", "dst": "B", "tokens": ["c2"]}]
    else:
        actors["park_c2"] = 0
        chans.append({"src": "park_c2", "dst": "park_c2", "tokens": ["c2"]})
    return {"actors": actors, "channels": chans}


def plain_model(variant: str, mode: str) -> dict:
    """The design's scenarios and the single-fault state machine, as plain
    data, to compare its periods and latency with SafeSADF's."""
    names = ["nominal", "post"] + (["takeover"] if variant == "cold" else [])
    states = {"nominal": ["nominal"] + (["takeover"] if variant == "cold" else ["post"]),
              "post": ["post"]}
    if variant == "cold":
        states["takeover"] = ["post"]
    return {"scenarios": {n: scenario(variant, mode, n) for n in names},
            "states": {n: {"scenario": n, "next": s} for n, s in states.items()},
            "initial": "nominal"}


def plain_periods(variant: str, mode: str) -> dict[str, Fraction]:
    """The exact period of each scenario repeated on its own."""
    from safesadf.check import maxplus
    pm = plain_model(variant, mode)
    return {n: maxplus.period(pm, n) for n in pm["scenarios"]}


def plain_period(variant: str, mode: str) -> Fraction:
    """The nominal period: the length of a step at the realistic time unit."""
    return plain_periods(variant, mode)["nominal"]


def _renamed(scn: dict, old: str, new: str, zero: bool = False) -> dict:
    ren = (lambda a: new if a == old else a)
    return {"actors": {ren(a): (0 if zero else t) for a, t in scn["actors"].items()},
            "channels": [{**c, "src": ren(c["src"]), "dst": ren(c["dst"])}
                         for c in scn["channels"]]}


def tool_latency(variant: str, mode: str) -> Fraction:
    """The takeover latency on the loss of P's card as SafeSADF defines it
    (design.md, Takeover latency): mu + lat(nominal*, [lost,] [takeover,]
    post, end^omega) - lat(nominal^omega), the lateness against the nominal
    output schedule, computed by the checker's max-plus analysis on the
    scenarios written here. It checks these scenarios against SafeSADF's
    figure; the chain itself uses the realised gaps between correct outputs,
    which are equal when the post-fault iteration is not slower than the
    nominal one and smaller otherwise."""
    from safesadf.check import maxplus
    nominal = scenario(variant, mode, "nominal")
    scns = {"nominal": nominal, "post": scenario(variant, mode, "post"),
            "lost": _renamed(nominal, "K", "K_lost"),
            "end": _renamed(nominal, "K", "K_end", zero=True)}
    then = ["post"]
    if variant == "cold":
        scns["takeover"] = scenario(variant, mode, "takeover")
        then = ["lost", "takeover", "post"]
    model = {"scenarios": scns, "states": {n: {"scenario": n, "next": list(scns)} for n in scns},
             "initial": "nominal"}
    mu = maxplus.period(model, "nominal")
    late = maxplus.latency(model, {"repeat": "nominal", "then": then, "forever": "end"}, mu, "K")
    ref = maxplus.latency(model, {"repeat": None, "then": [], "forever": "nominal"}, mu, "K")
    return mu + late - ref


Vector = tuple[tuple[str, Fraction], ...]


@dataclass(frozen=True)
class Timing:
    """The matrices of the scenarios of a design, and which tokens are
    parked (their core does not fire) in each."""
    matrix: Mapping[str, Mapping[str, Mapping[str, Fraction]]]
    parked: Mapping[str, frozenset[str]]
    p_done: Mapping[str, str]       # scenario -> token whose final time is P's completion

    @classmethod
    def of(cls, variant: str, mode: str) -> Timing:
        from safesadf.check import maxplus
        mats, parked = {}, {}
        for which in ("nominal", "takeover", "post"):
            s = scenario(variant, mode, which)
            mats[which] = maxplus.scenario_matrix(s, which)
            parked[which] = frozenset(t for c in s["channels"] for t in c.get("tokens", [])
                                      if c["src"].startswith("park_"))
        return cls(mats, parked, {"nominal": "c1"})

    def run(self, which: str, x: Mapping[str, Fraction]) -> dict[str, Fraction]:
        m = self.matrix[which]
        y = {r: max(d + x[c] for c, d in row.items()) for r, row in m.items()}
        floor = y["io"]
        for t in self.parked[which]:
            y[t] = max(y[t], floor)
        return y


INITIAL: Vector = (("c1", Fraction(0)), ("c2", Fraction(0)), ("io", Fraction(0)))


def _shift(y: Mapping[str, Fraction], by: Fraction) -> Vector:
    return tuple(sorted((k, v - by) for k, v in y.items()))


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Params:
    variant: str                    # cold, hot
    mode: str                       # mode of the spare's core: default, slow
    setting: str                    # iec (repair, proof tests), none
    tau: Decimal                    # hours per step
    pst: int = 50                   # process safety time (time units of the WCETs)
    io_rate: Decimal = Decimal("5e-7")
    ch_rate: Decimal = Decimal("5e-6")
    coverage: Decimal = Decimal("0.9")
    beta: Decimal = Decimal("0.02")
    beta_d: Decimal = Decimal("0.01")
    mttr: Decimal = Decimal("8")

    def rates(self) -> dict[str, Decimal]:
        c, b, bd = self.coverage, self.beta, self.beta_d
        lmax = self.ch_rate
        r = {"f0d": c * self.io_rate, "f0u": (1 - c) * self.io_rate,
             "f1d": (1 - bd) * c * self.ch_rate, "f1u": (1 - b) * (1 - c) * self.ch_rate,
             "f2d": (1 - bd) * c * self.ch_rate, "f2u": (1 - b) * (1 - c) * self.ch_rate,
             "gd": bd * c * lmax, "gu": b * (1 - c) * lmax}
        if self.setting == "iec":
            r["rep"] = 1 / self.mttr
        return r

    def probabilities(self) -> dict[str, Decimal]:
        return {e: 1 - (-r * self.tau).exp() for e, r in self.rates().items()}


State = tuple[str, Vector | None]
WHICH = {NOM: "nominal", LAT2: "nominal", LOST: "nominal", TKO: "takeover", POST: "post"}


def end_of_step(timing: Timing, params: Params, s0: str, x: Vector | None, s: str, lost: bool,
                stopped: bool) -> tuple[State, Fraction | None]:
    """The state after the iteration of status `s0` from tokens `x`, when
    the step's events left status `s`; and the gap of its output if correct.
    `lost`: a fault in this step destroyed its output; `stopped`: the
    application stopped in this step (or was stopped at its start)."""
    if s in ABSORBING:
        return (s, None), None
    if stopped:                              # stopped and repaired: restart
        return (s, INITIAL), None
    if s == s0 and s0 in NEXT_PHASE:         # the reaction goes on
        s = NEXT_PHASE[s0]
    y = timing.run(WHICH[s0], dict(x))
    if lost or s0 == LOST:
        return (s, tuple(sorted(y.items()))), None
    gap = y["io"]
    if gap > params.pst:
        return (UNSAFE, None), gap
    return (s, _shift(y, gap)), gap


def _after(m: int, j: int, q: Fraction) -> Decimal:
    """P(the j-th smallest of m independent uniform instants exceeds q)."""
    qd = Decimal(q.numerator) / Decimal(q.denominator)
    return sum((comb(m, i) * qd ** i * (1 - qd) ** (m - i) for i in range(j)), Decimal(0))


@dataclass
class Chain:
    params: Params
    states: list[State]
    index: dict[State, int]
    step: list[dict[int, Decimal]]          # sparse rows
    gaps: dict[str, set[Fraction]]          # status of the step -> correct output gaps seen

    @property
    def size(self) -> int:
        return len(self.states)


def build(params: Params) -> Chain:
    """The reachable states from (NOM, initial tokens) and the step matrix."""
    timing = Timing.of(params.variant, params.mode)
    probs = params.probabilities()
    events = list(probs)
    states: list[State] = []
    index: dict[State, int] = {}
    rows: list[dict[int, Decimal]] = []
    gaps: dict[str, set[Fraction]] = {}

    def idx(s: State) -> int:
        if s not in index:
            index[s] = len(states)
            states.append(s)
            rows.append({})
        return index[s]

    def finish(s0: str, x: Vector | None, s: str, lost: bool, stopped: bool) -> State:
        nxt, gap = end_of_step(timing, params, s0, x, s, lost, stopped)
        if gap is not None:
            gaps.setdefault(s0, set()).add(gap)
        return nxt

    def p_after_done(x: Vector | None, s0: str) -> Fraction:
        """The fraction of the iteration window (previous correct output to
        this iteration's output) in which P has already completed."""
        y = timing.run("nominal", dict(x))
        q = y["c1"] / y["io"]
        return min(max(q, Fraction(0)), Fraction(1))

    todo = [(NOM, INITIAL)]
    idx(todo[0])
    seen = {todo[0]}
    while todo:
        st = todo.pop()
        s0, x = st
        out: dict[State, Decimal] = {}
        if s0 == UNSAFE:
            out[st] = Decimal(1)
        else:
            q = p_after_done(x, s0) if s0 == NOM and params.variant == "cold" else None
            memo: dict[tuple, dict[State, Decimal]] = {}

            def walk(rest: frozenset[str], s: str, lost: bool, stopped: bool, j: int,
                     m: int) -> dict[State, Decimal]:
                """The distribution of the next state when the events `rest`
                are still to act, in uniformly random order, on status `s`;
                `j` is the rank of the next one among the step's `m` events."""
                key = (rest, s, lost, stopped, j, m)
                if key in memo:
                    return memo[key]
                if not rest or s == UNSAFE:
                    res = {finish(s0, x, s, lost, stopped): Decimal(1)}
                    memo[key] = res
                    return res
                res: dict[State, Decimal] = {}
                share = Decimal(1) / len(rest)

                def add(d: dict[State, Decimal], wt: Decimal) -> None:
                    for k, p in d.items():
                        res[k] = res.get(k, Decimal(0)) + p * wt

                for e in sorted(rest):
                    others = rest - {e}
                    # once stopped, only repair acts in the rest of the step
                    t = None if stopped and e != "rep" else rule(s, e, params.setting)
                    if t is None:
                        add(walk(others, s, lost, stopped, j + 1, m), share)
                    elif t == FAULT:
                        # hot: the spare has the result; after a repair within a
                        # post-fault step, P had not rejoined and B still delivers
                        if params.variant == "hot" or s0 != NOM:
                            add(walk(others, POST, lost, stopped, j + 1, m), share)
                        else:
                            a = _after(m, j, q)          # the fault after P completed
                            if a:
                                add(walk(others, LOST, lost, stopped, j + 1, m), share * a)
                            if 1 - a:
                                add(walk(others, TKO, True, stopped, j + 1, m), share * (1 - a))
                    else:
                        add(walk(others, t, lost, stopped or t == SAFE, j + 1, m), share)
                memo[key] = res
                return res

            for occ in itertools.product((False, True), repeat=len(events)):
                w = Decimal(1)
                for e, o in zip(events, occ):
                    w *= probs[e] if o else 1 - probs[e]
                if w == 0:
                    continue
                happened = frozenset(e for e, o in zip(events, occ) if o)
                for nxt, p in walk(happened, s0, False, s0 == SAFE, 1, len(happened)).items():
                    out[nxt] = out.get(nxt, Decimal(0)) + w * p
        i = idx(st)
        for nxt, p in out.items():
            k = idx(nxt)
            rows[i][k] = rows[i].get(k, Decimal(0)) + p
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return Chain(params, states, index, rows, gaps)


# ---------------------------------------------------------------------------
# Solution
# ---------------------------------------------------------------------------
def _dense(c: Chain) -> list[list[Decimal]]:
    n = c.size
    m = [[Decimal(0)] * n for _ in range(n)]
    for i, row in enumerate(c.step):
        for k, p in row.items():
            m[i][k] = p
    return m


def _mul(a: list[list[Decimal]], b: list[list[Decimal]]) -> list[list[Decimal]]:
    n = len(a)
    bt = list(zip(*b))
    return [[sum((x * y for x, y in zip(a[i], bt[k]) if x and y), Decimal(0)) for k in range(n)]
            for i in range(n)]


def _vmul(v: list[Decimal], a: list[list[Decimal]]) -> list[Decimal]:
    n = len(v)
    return [sum((v[i] * a[i][k] for i in range(n) if v[i] and a[i][k]), Decimal(0))
            for k in range(n)]


def _power_apply(v: list[Decimal], a: list[list[Decimal]], n: int) -> tuple[list[Decimal], int]:
    """v * a^n by repeated squaring; the number of sequential products."""
    depth = 0
    sq = a
    while n:
        if n & 1:
            v = _vmul(v, sq)
            depth += 1
        n >>= 1
        if n:
            sq = _mul(sq, sq)
            depth += 1
    return v, depth


def _link(c: Chain) -> list[list[Decimal]]:
    """The proof test: LAT2 states to SAFE, every other state stays."""
    n = c.size
    m = [[Decimal(0)] * n for _ in range(n)]
    safe = c.index[(SAFE, None)] if (SAFE, None) in c.index else None
    for i, (s, _) in enumerate(c.states):
        if s == LAT2 and safe is not None:
            m[i][safe] = Decimal(1)
        else:
            m[i][i] = Decimal(1)
    return m


@dataclass(frozen=True)
class Solution:
    unsafe: Decimal
    safe: Decimal
    error_bound: Decimal
    depth: int


def test_steps(steps: int, t1_steps: Fraction | None) -> list[int]:
    """The steps after which a proof test acts: the step nearest each
    multiple of the proof-test interval (in steps) within the mission."""
    if t1_steps is None:
        return []
    out, k = [], 1
    while k * t1_steps <= steps:
        n = round(k * t1_steps)
        if 0 < n <= steps:
            out.append(n)
        k += 1
    return out


def _phases(steps: int, tests: Sequence[int]) -> list[tuple[int, bool]]:
    """(length, proof test after it) for each phase of the mission."""
    out, last = [], 0
    for t in tests:
        out.append((t - last, True))
        last = t
    if steps > last:
        out.append((steps - last, False))
    return out


def solve(c: Chain, steps: int, tests: Sequence[int] = ()) -> Solution:
    """The distribution after `steps` steps from (NOM, initial tokens), with
    a proof test after each step of `tests`, by repeated squaring (one power
    of the step matrix per distinct phase length). Every entry is a sum of
    products of non-negative numbers, so each sequential product adds a
    relative rounding error of at most (n + 1) * 10^(1-PREC) per entry;
    `error_bound` bounds the accumulated error on a probability by that
    times the number of sequential products."""
    a = _dense(c)
    v = [Decimal(0)] * c.size
    v[c.index[(NOM, INITIAL)]] = Decimal(1)
    link = _link(c)
    powers: dict[int, tuple[list[list[Decimal]], int]] = {}
    depth = 0
    for length, test in _phases(steps, tests):
        if length not in powers:
            powers[length] = _power_matrix(a, length)
        mat, d = powers[length]
        v = _vmul(v, mat)
        depth = max(depth, d) + 1
        if test:
            v = _vmul(v, link)
    unit = (c.size + 1) * Decimal(10) ** (1 - PREC)
    phases = len(_phases(steps, tests))
    bound = (depth + phases) * unit * (1 + (depth + phases) * unit)
    return Solution(_prob(c, v, UNSAFE), _prob(c, v, SAFE), bound, depth + phases)


def _power_matrix(a: list[list[Decimal]], n: int) -> tuple[list[list[Decimal]], int]:
    """a^n by repeated squaring; the number of sequential products."""
    size = len(a)
    result: list[list[Decimal]] | None = None
    depth, sq = 0, a
    while n:
        if n & 1:
            result = sq if result is None else _mul(result, sq)
            depth += 1
        n >>= 1
        if n:
            sq = _mul(sq, sq)
            depth += 1
    if result is None:
        result = [[Decimal(int(i == k)) for k in range(size)] for i in range(size)]
    return result, depth


def forward(c: Chain, steps: int, tests: Sequence[int] = ()) -> Solution:
    """The same distribution by iterating one step at a time."""
    v = {c.index[(NOM, INITIAL)]: Decimal(1)}
    safe = c.index.get((SAFE, None))
    tested = set(tests)
    for k in range(1, steps + 1):
        nv: dict[int, Decimal] = {}
        for i, p in v.items():
            for j, q in c.step[i].items():
                nv[j] = nv.get(j, Decimal(0)) + p * q
        if k in tested:
            for i in [i for i in nv if c.states[i][0] == LAT2]:
                nv[safe] = nv.get(safe, Decimal(0)) + nv.pop(i)
        v = nv
    vec = [v.get(i, Decimal(0)) for i in range(c.size)]
    unit = (c.size + 1) * Decimal(10) ** (1 - PREC)
    bound = (steps + len(tested)) * unit * (1 + (steps + len(tested)) * unit)
    return Solution(_prob(c, vec, UNSAFE), _prob(c, vec, SAFE), bound, steps)


def _prob(c: Chain, v: Sequence[Decimal], status: str) -> Decimal:
    return sum((p for (s, _), p in zip(c.states, v) if s == status), Decimal(0))


# ---------------------------------------------------------------------------
# PRISM
# ---------------------------------------------------------------------------
def prism_model(c: Chain) -> str:
    """The step matrix as a PRISM DTMC: one variable, the state's index;
    probabilities to 17 significant digits."""
    lines = ["// " + f"{c.params.variant} duplex, spare core {c.params.mode}, "
             f"setting {c.params.setting}, tau {c.params.tau} h", "dtmc", "",
             "module chain", f"  s : [0..{c.size - 1}] init {c.index[(NOM, INITIAL)]};"]
    for i, row in enumerate(c.step):
        terms = " + ".join(f"{format(p, '.16e')}:(s'={k})" for k, p in sorted(row.items()) if p)
        lines.append(f"  [] s={i} -> {terms};")
    lines.append("endmodule")
    lines.append("")
    for name, status in (("unsafe", UNSAFE), ("safe", SAFE), ("latent", LAT2)):
        ids = [str(i) for i, (st, _) in enumerate(c.states) if st == status]
        expr = " | ".join(f"s={i}" for i in ids) or "false"
        lines.append(f'label "{name}" = {expr};')
    return "\n".join(lines) + "\n"
