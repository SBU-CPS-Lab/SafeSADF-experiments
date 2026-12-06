"""Execution check of the takeover latency (EC2): a discrete-event execution
of the static orders of a design, with a fault unit lost at a random instant.

SafeSADF's takeover latency `L_u` (SafeSADF/docs/design.md, Takeover latency)
is the longest interval without a correct output across the loss of fault
unit `u`, measured against the nominal output schedule: output `k` is due at
`k * mu + lat(nominal^w)`, and the first correct output after the loss comes
at `k * mu + lat(nominal*, F)` at the latest. The tool computes it by
max-plus analysis (SDF3, and exactly in the checker). This module executes
the design instead, and shares no code with SafeSADF: it imports nothing
from the `safesadf` package (`conf_exec.independent` asserts this) and reads
the problem, the design, the evaluation file and the check log with readers
of its own.

What is read, and from where:

- the application graphs (SDF3 `sdf` and `fsmsadf` files, single-rate), the
  platform (slot -> card), the WCET table (its keys), the safety
  specification (SILs, fault model, loss reactions) and the pattern
  catalogue, from the problem file;
- the graph of every scenario is built here: the chosen pattern of every
  actor applied to the application graph (input fan-out copies, the
  pattern's own edges, the channels of an explicit-voter owner leaving its
  output role), with the component nodes named `<actor>_c<k>` by the
  documented first-fit rule over the actor's admissible patterns;
- the nodes that fire in each scenario and their static orders, from the
  design; the execution time of every node in every scenario, from the
  evaluation file (both are what the checker validated).

Execution semantics (the model's, made operational):

- Self-timed. Each core runs the nodes of its static order of the
  iteration's scenario; a firing starts when its core is free and every
  input channel of the scenario holds a token; it consumes one token per
  input and produces one per output. Channels are FIFO queues of token
  instants that persist across scenarios by name; a channel whose ends do
  not both fire in a scenario keeps its tokens (parked). Every initial
  token is available at time 0, as in SDF3's latency analysis.
- Time-triggered source (optional): every node of an actor without an input
  channel may not start iteration `k` before `k * mu`.
- Execution times: each firing takes a time in [f * W, W] (W from the
  evaluation file), by regime: `wcet` (W), `uniform` (W * k / 1000, k a
  uniform integer in [1000 f, 1000]), `two_point` (f * W or W, each with
  probability 1/2), `fast_then_slow` (f * W for a firing that starts before
  the fault instant, W after it).
- Fault: unit `u` (a card) is lost at instant `t`; it is fail-silent. The
  first iteration that has a firing on `u` not completed by `t` is the
  iteration of the loss: there, every firing on `u` that would end after `t`
  delivers nothing, and its consumers learn it by timeout at its WCET (the
  firing "ends" at start + W). The next iteration runs the scenario
  `takeover_u` if the design has one, else `post_u`; then `post_u` for ever
  (delayed detection: the scenario switches at the iteration boundary).
- Applications with scenarios of their own (the case study) follow a random
  walk on their state machine, uniform over the transitions of each state.
- Output: in an iteration, the completion of the last output node of the
  application's scenario graph that fires (a sink actor, or the output role
  of its pattern); an iteration in which none fires has no output. The
  output of the iteration of the loss is lost or kept by the documented
  rule (SafeSADF/docs/design.md, "Iteration of the fault"): it is kept when
  every affected actor of the application has a reaction for its lost roles
  that switches without a takeover iteration, keeps the pattern's output
  role, and fires after the switch only roles that fired in nominal
  operation in the same state. A loss without such a reaction (`drop`)
  loses it. The rule is compared with the checker's `output_lost`.

The fault instant is uniform over FAULT_WINDOW nominal periods from the
completion of the iteration of the first output. A unit that holds no node
of nominal operation (a cold spare's card) is lost in the iteration running
at the fault instant.

Correct outputs are indexed as the analysis counts them: the lost output of
the iteration of the loss does not count. Measured per run, over the
correct outputs from the first one after the loss up to the first one of a
post-fault iteration (the outputs the analysis compares; it cuts there):
the real gap (largest interval between consecutive correct outputs), the
gap against the due schedule (largest interval from the due instant
`(k-1) * mu + lat_nom` of the preceding correct output to output k,
`lat_nom` the largest lateness of a nominal execution at the WCETs with the
same source model, over the application-scenario sequences of the
analysis' nominal^w, in which every scenario may start and follow every
other; the lateness over the sequences that the application's machine
admits is kept beside it), the first real gap (first correct output after
the loss minus the last one before it), the largest gap between correct outputs
later in the post-fault mode, the outputs before the loss later than the
due schedule (a check: none), and the decision slack (the start of the
first firing of the iteration after the loss that differs from nominal
operation, minus the latest timeout or detector completion in the iteration
of the loss; negative: the next scenario starts before the loss is known).

All times are exact rationals (`fractions.Fraction`).
"""
from __future__ import annotations

import itertools
import json
import random
import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import yaml

REGIMES = ("wcet", "uniform", "two_point", "fast_then_slow")
SOURCES = ("self_timed", "time_triggered")
DRAW_GRID = 1000               # execution times on a 1/1000 grid of the WCET
FAULT_GRID = 10 ** 6           # fault instants on a 10^6 grid of the window
FAULT_WINDOW = 20              # the window: 20 nominal periods after the first output
AFTER = 5                      # iterations simulated after the first correct output
GIVE_UP = 300                  # iterations after the loss without a correct output
CONTROL_ITERS = 40             # fault-free control runs
PERIOD_FROM, PERIOD_TO = 200, 400   # iterations over which a mode period is measured
LAT_HORIZON = 60               # iterations of a nominal run for lat_nom


class SimError(Exception):
    """The inputs do not fit the simulator's reading (a cross-check failed)."""


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------
@dataclass
class Channel:
    name: str
    src: str
    dst: str
    tokens: int


@dataclass
class Graph:
    actors: dict[str, str]                # name -> type, in file order
    channels: list[Channel]

    @property
    def sinks(self) -> list[str]:
        feeding = {c.src for c in self.channels if c.src != c.dst}
        return [a for a in self.actors if a not in feeding]

    @property
    def sources(self) -> set[str]:
        fed = {c.dst for c in self.channels if c.src != c.dst}
        return {a for a in self.actors if a not in fed}


@dataclass
class App:
    name: str
    graphs: dict[str | None, Graph]       # app scenario (None for SDF) -> graph
    initial: str | None = None
    transitions: dict[str, list[str]] = field(default_factory=dict)

    @property
    def has_scenarios(self) -> bool:
        return self.initial is not None


def _sdf_graph(el: ET.Element) -> Graph:
    actors: dict[str, str] = {}
    rates_ok = True
    for a in el.findall("actor"):
        actors[a.get("name")] = a.get("type") or a.get("name")
        for p in a.findall("port"):
            if p.get("rate", "1") != "1":
                rates_ok = False
    if not rates_ok:
        raise SimError("multi-rate graphs are outside the simulator")
    chans = [Channel(c.get("name"), c.get("srcActor"), c.get("dstActor"),
                     int(c.get("initialTokens", "0"))) for c in el.findall("channel")]
    for c in chans:
        if c.src == c.dst:
            raise SimError(f"channel {c.name}: self-loops are outside the simulator")
    return Graph(actors, chans)


def read_app(path: Path) -> App:
    root = ET.parse(path).getroot()
    if root.tag.startswith("{"):
        raise SimError(f"{path}: namespaced SDF3 files are outside the simulator")
    ag = root.find("applicationGraph")
    kind = root.get("type")
    if kind == "sdf":
        return App(ag.get("name"), {None: _sdf_graph(ag.find("sdf"))})
    if kind == "fsmsadf":
        graphs_by_name = {g.get("name"): _sdf_graph(g)
                          for g in ag.find("fsmsadf").findall("scenariograph")}
        scen = {s.get("name"): graphs_by_name[s.get("graph")]
                for s in ag.find("fsmsadfProperties").find("scenarios").findall("scenario")}
        fsm = ag.find("fsm")
        state_scn = {s.get("name"): s.get("scenario") for s in fsm.findall("state")}
        if any(k != v for k, v in state_scn.items()):
            raise SimError("FSM states must be named by their scenarios")
        trans = {s.get("name"): [t.get("destination") for t in s.findall("transition")]
                 for s in fsm.findall("state")}
        return App(ag.get("name"), scen, fsm.get("initialstate"), trans)
    raise SimError(f"{path}: unknown SDF3 type {kind!r}")


@dataclass
class Slot:
    index: int
    card: int
    core_type: str
    max_sil: int


def read_platform(path: Path) -> list[Slot]:
    root = ET.parse(path).getroot()
    slots, card = [], 0
    for tpl in root.findall("fcr_template"):
        for _ in range(int(tpl.get("max_instances", "1"))):
            for proc in tpl.findall("processor"):
                for _ in range(int(proc.get("count", "1"))):
                    slots.append(Slot(len(slots), card, proc.get("model"),
                                      int(proc.get("max_sil", "4"))))
            card += 1
    return slots


def read_wcet_keys(path: Path) -> set[str]:
    return {m.get("task_type") for m in ET.parse(path).getroot().findall("mapping")}


@dataclass
class Safety:
    fault_model: set[str]
    fault_unit: str
    default_sil: int
    default_loss: str
    sil: dict[str, int]
    loss: dict[str, str]


def read_safety(path: Path) -> Safety:
    root = ET.parse(path).getroot()
    fm = root.get("fault_model", "random_hw")
    model = {"random_hw", "systematic_sw"} if fm == "both" else {fm}
    d = root.find("default")
    sil, loss = {}, {}
    for a in root.findall("actor"):
        if a.get("sil") is not None:
            sil[a.get("name")] = int(a.get("sil"))
        if a.get("loss") is not None:
            loss[a.get("name")] = a.get("loss")
    return Safety(model, root.get("fault_unit", "fcr"),
                  int(d.get("sil", "0")) if d is not None else 0,
                  d.get("loss", "fail_safe") if d is not None else "fail_safe", sil, loss)


@dataclass
class Problem:
    apps: list[App]
    slots: list[Slot]
    wcet_keys: set[str]
    safety: Safety
    catalogue: dict[str, dict]           # id -> record, in catalogue order


def read_problem(path: Path) -> Problem:
    path = Path(path)
    spec = yaml.safe_load(path.read_text())

    def rel(p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else path.parent / q
    cat = yaml.safe_load(rel(spec["patterns"]).read_text())["patterns"]
    return Problem([read_app(rel(a)) for a in spec["applications"]],
                   read_platform(rel(spec["platform"])), read_wcet_keys(rel(spec["wcet"])),
                   read_safety(rel(spec["safety"])), {r["id"]: r for r in cat})


# ---------------------------------------------------------------------------
# Patterns: admissibility, component names, roles, modes
# ---------------------------------------------------------------------------
def _state(x) -> str:
    """A role state as text: 'on', 'off' or the WCET key template."""
    if x is True or x == "on":
        return "on"
    if x is False or x == "off":
        return "off"
    if isinstance(x, dict) and set(x) == {"wcet_type"}:
        return x["wcet_type"]
    raise SimError(f"unknown role state {x!r}")


def roles_of(rec: dict) -> list[str]:
    return ["owner"] + [c["role"] for c in rec.get("components", [])]


def _resolve(template: str, owner_key: str) -> str:
    return template.replace("<owner>", owner_key)


class Patterns:
    """The chosen pattern of every actor, its component nodes and its modes."""

    def __init__(self, prob: Problem, choice: dict[str, tuple[str, str]]):
        self.prob = prob
        self.choice = choice                         # "app.actor" -> (pattern, variant)
        self.nodes: dict[str, dict[str, str]] = {}   # "app.actor" -> role -> node name
        for app in prob.apps:
            holders: dict[str, list[Graph]] = {}
            for g in app.graphs.values():
                for a in g.actors:
                    holders.setdefault(a, []).append(g)
            for a, graphs in holders.items():
                q = f"{app.name}.{a}"
                if q not in choice:
                    raise SimError(f"no pattern chosen for {q}")
                layout = self._layout(a, graphs)
                pat = choice[q][0]
                rec = prob.catalogue[pat]
                nodes = {"owner": a}
                for role, k in layout[pat].items():
                    nodes[role] = f"{a}_c{k}"
                self.nodes[q] = nodes

    def owner_key(self, actor: str, g: Graph) -> str:
        return actor if actor in self.prob.wcet_keys else g.actors[actor]

    def _admissible(self, actor: str, graphs: list[Graph], rec: dict) -> bool:
        s = self.prob.safety
        sil = s.sil.get(actor, s.default_sil)
        if sil not in rec.get("achieves_sil", []):
            return False
        if not s.fault_model <= set(rec.get("covers_faults", [])):
            return False
        for g in graphs:
            ok = self.owner_key(actor, g)
            keys = [ok] + [_resolve(c["wcet_type"], ok) for c in rec.get("components", [])]
            if any(k not in self.prob.wcet_keys for k in keys):
                return False
        return self._placeable(sil, rec)

    def _placeable(self, sil: int, rec: dict) -> bool:
        roles = roles_of(rec)
        slots = [x for x in self.prob.slots if x.max_sil >= sil]
        rels = [r for r in rec.get("placement", []) if r.get("for") in self.prob.safety.fault_model
                or r.get("for") is None]
        for r in rels:
            if r["relation"] not in ("DIFFERENT_FCR", "DIFFERENT"):
                raise SimError(f"placement relation {r['relation']} is outside the simulator")
        for combo in itertools.product(range(len(slots)), repeat=len(roles)):
            where = dict(zip(roles, combo))
            good = True
            for r in rels:
                ms = r["members"]
                vals = ([slots[where[m]].card for m in ms] if r["relation"] == "DIFFERENT_FCR"
                        else [where[m] for m in ms])
                if len(set(vals)) != len(vals):
                    good = False
                    break
            if good:
                return True
        return False

    def _layout(self, actor: str, graphs: list[Graph]) -> dict[str, dict[str, int]]:
        """Pattern -> role -> component slot index: first fit, per WCET type,
        over the admissible patterns in catalogue order."""
        types: list[str] = []
        out: dict[str, dict[str, int]] = {}
        for pid, rec in self.prob.catalogue.items():
            if not self._admissible(actor, graphs, rec):
                continue
            used: set[int] = set()
            mine: dict[str, int] = {}
            for c in rec.get("components", []):
                k = next((i for i, t in enumerate(types) if t == c["wcet_type"] and i not in used),
                         None)
                if k is None:
                    types.append(c["wcet_type"])
                    k = len(types) - 1
                used.add(k)
                mine[c["role"]] = k
            out[pid] = mine
        return out

    def record(self, q: str) -> dict:
        return self.prob.catalogue[self.choice[q][0]]

    def output_role(self, q: str) -> str:
        return self.record(q).get("output_from", "owner") or "owner"

    def nominal_mode(self, q: str) -> dict[str, str]:
        rec, var = self.record(q), self.choice[q][1]
        vs = rec.get("variants")
        mode = {} if not vs else (vs[var].get("nominal") or {})
        return {r: _state(mode.get(r, "on")) for r in roles_of(rec)}

    def reactions(self, q: str) -> list[dict]:
        rec, var = self.record(q), self.choice[q][1]
        vs = rec.get("variants") or {}
        own = (vs.get(var) or {}).get("reactions")
        return list(own if own is not None else rec.get("reactions", []))


# ---------------------------------------------------------------------------
# The model of one design
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Edge:
    id: tuple
    src: str
    dst: str
    tokens: int


class Model:
    """A design on its problem: the graph of every combined scenario, the
    static orders and the execution times."""

    def __init__(self, problem: Path, design: Path, evaluation: Path):
        self.prob = read_problem(problem)
        d = json.loads(Path(design).read_text())
        ev = json.loads(Path(evaluation).read_text())
        if self.prob.safety.fault_unit != "fcr":
            raise SimError("only card fault units are simulated")
        self.choice = {q: (v["pattern"], v["variant"]) for q, v in d["patterns"].items()}
        self.pat = Patterns(self.prob, self.choice)
        self.orders: dict[str, dict[int, list[str]]] = {
            s: {e["slot"]: list(e["order"]) for e in v} for s, v in d["scenarios"].items()}
        self.times: dict[str, dict[str, Fraction]] = {
            s: {n: Fraction(x) for n, x in v.items()} for s, v in ev["execution_times"].items()}
        self.apps = {a.name: a for a in self.prob.apps}
        self.slot_card = {x.index: x.card for x in self.prob.slots}
        # edges of every application graph, qualified node names
        self.edges: dict[tuple[str, str | None], list[Edge]] = {}
        self.out_nodes: dict[tuple[str, str | None], list[str]] = {}
        self.source_nodes: dict[tuple[str, str | None], set[str]] = {}
        for app in self.prob.apps:
            for sc, g in app.graphs.items():
                self.edges[(app.name, sc)] = self._edges(app.name, g)
                self.out_nodes[(app.name, sc)] = [
                    f"{app.name}.{self.pat.nodes[f'{app.name}.{a}'][self.pat.output_role(f'{app.name}.{a}')]}"
                    for a in g.sinks]
                self.source_nodes[(app.name, sc)] = {
                    f"{app.name}.{n}" for a in g.sources
                    for n in self.pat.nodes[f"{app.name}.{a}"].values()}
        self.all_edges = {e.id: e for es in self.edges.values() for e in es}
        self._check_names()
        self._cache: dict[str, tuple] = {}

    def _edges(self, app: str, g: Graph) -> list[Edge]:
        P = self.pat
        Q = lambda n: f"{app}.{n}"                                   # noqa: E731
        out = []

        def out_node(a: str) -> str:
            q = Q(a)
            rec = P.record(q)
            if rec.get("voter") == "explicit":
                return P.nodes[q][P.output_role(q)]
            return a
        for c in g.channels:
            src = out_node(c.src)
            out.append(Edge((app, "ch", c.name), Q(src), Q(c.dst), c.tokens))
            for r in P.record(Q(c.dst)).get("input_fanout", []) or []:
                out.append(Edge((app, "in", c.name, r), Q(src), Q(P.nodes[Q(c.dst)][r]),
                                c.tokens))
        for a in g.actors:
            rec = P.record(Q(a))
            for i, e in enumerate(rec.get("edges", []) or []):
                out.append(Edge((app, "pe", a, i), Q(P.nodes[Q(a)][e["from"]]),
                                Q(P.nodes[Q(a)][e["to"]]), int(e.get("tokens", 0))))
        return out

    def _check_names(self) -> None:
        known = {f"{q.split('.')[0]}.{n}" for q, roles in self.pat.nodes.items()
                 for n in roles.values()}
        for s, o in self.orders.items():
            for nodes in o.values():
                for n in nodes:
                    if n not in known:
                        raise SimError(f"design node {n} (scenario {s}) is not a node of the "
                                       "simulator's graph")
            if set(self.times.get(s, {})) != {n for ns in o.values() for n in ns}:
                raise SimError(f"scenario {s}: the evaluation file times other nodes "
                               "than the design binds")

    # -- scenarios ---------------------------------------------------------
    def scenario_name(self, health: str, app_states: dict[str, str]) -> str:
        parts = [health] + [app_states[a.name] for a in self.prob.apps if a.has_scenarios]
        return "__".join(parts)

    def app_scenarios(self, name: str) -> dict[str, str | None]:
        parts = name.split("__")
        out, i = {}, 1
        for a in self.prob.apps:
            if a.has_scenarios:
                out[a.name] = parts[i]
                i += 1
            else:
                out[a.name] = None
        return out

    def health_names(self) -> set[str]:
        return {s.split("__")[0] for s in self.orders}

    def structure(self, s: str):
        """Firing set, edges, in-edges, out-edges, output nodes per app and
        source nodes of combined scenario `s`."""
        if s in self._cache:
            return self._cache[s]
        if s not in self.orders:
            raise SimError(f"the design has no scenario {s}")
        fire = {n for ns in self.orders[s].values() for n in ns}
        sc = self.app_scenarios(s)
        es = [e for a, x in sc.items() for e in self.edges[(a, x)]
              if e.src in fire and e.dst in fire]
        ins: dict[str, list[Edge]] = {n: [] for n in fire}
        outs: dict[str, list[Edge]] = {n: [] for n in fire}
        for e in es:
            ins[e.dst].append(e)
            outs[e.src].append(e)
        outputs = {a: [n for n in self.out_nodes[(a, x)] if n in fire] for a, x in sc.items()}
        sources = set().union(*(self.source_nodes[(a, x)] for a, x in sc.items())) & fire
        r = (fire, es, ins, outs, outputs, sources)
        self._cache[s] = r
        return r

    def nominal_on(self, slots: set[int]) -> bool:
        """Whether a node of nominal operation is bound to one of `slots`."""
        return any(sl in slots for s, o in self.orders.items()
                   if s.split("__")[0] == "nominal" for sl, ns in o.items() if ns)

    def unit_slots(self, unit: str) -> set[int]:
        if not unit.startswith("f"):
            raise SimError(f"unit {unit}: only card units are simulated")
        card = int(unit[1:])
        return {i for i, c in self.slot_card.items() if c == card}

    # -- the documented rule for the output of the iteration of the loss --
    def affected(self, app: str, unit: str) -> dict[str, set[str]]:
        """Actor -> roles on the unit, for the actors of `app` with a node
        bound to the unit in some nominal scenario."""
        slots = self.unit_slots(unit)
        on_unit = {n for s, o in self.orders.items() if s.split("__")[0] == "nominal"
                   for sl, ns in o.items() if sl in slots for n in ns}
        out: dict[str, set[str]] = {}
        for q, roles in self.pat.nodes.items():
            if q.split(".")[0] != app:
                continue
            lost = {r for r, n in roles.items() if f"{app}.{n}" in on_unit}
            if lost:
                out[q] = lost
        return out

    def output_lost(self, app: str, unit: str) -> bool:
        for q, lost in self.affected(app, unit).items():
            reaction = next((r for r in self.pat.reactions(q) if set(r["when_lost"]) == lost),
                            None)
            if reaction is None:
                return True                                   # loss reaction: drop
            if reaction.get("transition") is not None:
                return True
            if self.pat.output_role(q) in lost:
                return True
            nom = self.pat.nominal_mode(q)
            post = {r: _state((reaction.get("post") or {}).get(r, "on")) for r in nom}
            if any(post[r] != "off" and post[r] != nom[r] for r in nom):
                return True
        return False

    def detectors(self, app: str, unit: str) -> set[str]:
        out = set()
        for q in self.affected(app, unit):
            rec = self.pat.record(q)
            if rec.get("detector"):
                out.add(f"{app}.{self.pat.nodes[q][rec['detector']]}")
        return out


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
@dataclass
class Firing:
    start: Fraction
    end: Fraction
    ghost: bool


@dataclass
class Trace:
    scenarios: list[str]
    firings: list[dict[str, Firing]]
    outputs: dict[str, list[tuple[int, Fraction]]]     # app -> (iteration, instant)
    lost: int | None


class Durations:
    """Execution time of each firing under a regime; random draws memoised
    per (iteration, node), so that a replay gives the same times."""

    def __init__(self, regime: str, fraction: Fraction, rng: random.Random):
        if regime not in REGIMES:
            raise SimError(f"unknown regime {regime}")
        self.regime, self.f, self.rng = regime, fraction, rng
        self.memo: dict[tuple[int, str], Fraction] = {}
        self.lo = int(fraction * DRAW_GRID)

    def __call__(self, j: int, node: str, w: Fraction, start: Fraction,
                 t_fault: Fraction | None) -> Fraction:
        if self.regime == "wcet":
            return w
        if self.regime == "fast_then_slow":
            return self.f * w if t_fault is None or start < t_fault else w
        key = (j, node)
        x = self.memo.get(key)
        if x is None:
            if self.regime == "uniform":
                x = Fraction(self.rng.randint(self.lo, DRAW_GRID), DRAW_GRID)
            else:
                x = self.f if self.rng.getrandbits(1) else Fraction(1)
            self.memo[key] = x
        return x * w


class AppWalk:
    """The application scenarios of every iteration: a random walk per
    application machine, memoised, or a fixed sequence."""

    def __init__(self, model: Model, rng: random.Random | None,
                 fixed: dict[str, list[str]] | None = None):
        self.model, self.rng, self.fixed = model, rng, fixed or {}
        self.seq: list[dict[str, str]] = []

    def __call__(self, j: int) -> dict[str, str]:
        while len(self.seq) <= j:
            cur = {}
            for a in self.model.prob.apps:
                if not a.has_scenarios:
                    continue
                if a.name in self.fixed:
                    f = self.fixed[a.name]
                    cur[a.name] = f[min(len(self.seq), len(f) - 1)]
                elif not self.seq:
                    cur[a.name] = a.initial
                else:
                    cur[a.name] = self.rng.choice(a.transitions[self.seq[-1][a.name]])
            self.seq.append(cur)
        return self.seq[j]


def simulate(model: Model, health_of, walk: AppWalk, dur: Durations, n_max: int,
             unit: str | None = None, t_fault: Fraction | None = None,
             release: Fraction | None = None, stop=None) -> Trace:
    """Execute iterations 0, 1, ... The health mode of an iteration is
    `health_of(j, lost)` (lost: the iteration of the loss, or None). With a
    unit and a fault instant, the first iteration with a firing on the unit
    not completed by the instant is the iteration of the loss. `stop(trace,
    j)` ends the run after iteration j."""
    queues: dict[tuple, deque] = {eid: deque([Fraction(0)] * e.tokens)
                                  for eid, e in model.all_edges.items()}
    core = {i: Fraction(0) for i in model.slot_card}
    dead = model.unit_slots(unit) if unit is not None else set()
    # a unit that holds no node of nominal operation (a cold spare's card):
    # its loss takes effect at the boundary of the iteration running then
    silent = unit is not None and not model.nominal_on(dead)
    tr = Trace([], [], {a: [] for a in model.apps}, None)
    for j in range(n_max):
        health = health_of(j, tr.lost)
        s = model.scenario_name(health, walk(j))
        fire, es, ins, outs, outputs, sources = model.structure(s)
        times = model.times[s]
        orders = model.orders[s]
        pos = {sl: 0 for sl in orders}
        done: dict[str, Firing] = {}
        lost_here = False
        left = len(fire)
        while left:
            progress = False
            for sl, order in orders.items():
                while pos[sl] < len(order):
                    v = order[pos[sl]]
                    if any(not queues[e.id] for e in ins[v]):
                        break
                    start = core[sl]
                    for e in ins[v]:
                        h = queues[e.id][0]
                        if h > start:
                            start = h
                    if release is not None and v in sources and j * release > start:
                        start = j * release
                    for e in ins[v]:
                        queues[e.id].popleft()
                    w = times[v]
                    end = start + dur(j, v, w, start, t_fault)
                    ghost = False
                    if sl in dead and t_fault is not None and tr.lost is None and end > t_fault:
                        ghost, lost_here, end = True, True, start + w
                    elif sl in dead and tr.lost is not None:
                        raise SimError(f"scenario {s} binds {v} to the lost unit {unit}")
                    done[v] = Firing(start, end, ghost)
                    for e in outs[v]:
                        queues[e.id].append(end)
                    core[sl] = end
                    pos[sl] += 1
                    left -= 1
                    progress = True
            if not progress:
                raise SimError(f"scenario {s}, iteration {j}: the static orders deadlock")
        if (silent and t_fault is not None and tr.lost is None
                and max(x.end for x in done.values()) > t_fault):
            lost_here = True
        tr.scenarios.append(s)
        tr.firings.append(done)
        if lost_here:
            tr.lost = j
        for a, ns in outputs.items():
            if ns:
                tr.outputs[a].append((j, max(done[n].end for n in ns)))
        if stop is not None and stop(tr, j):
            break
    return tr


def nominal_only(j, lost):
    return "nominal"


def health_after(unit: str, has_takeover: bool):
    def h(j, lost):
        if lost is None or j <= lost:
            return "nominal"
        if j == lost + 1 and has_takeover:
            return f"takeover_{unit}"
        return f"post_{unit}"
    return h


# ---------------------------------------------------------------------------
# Figures of the fault-free execution at the WCETs
# ---------------------------------------------------------------------------
def _app_sequences(model: Model) -> list[tuple[dict[str, list[str]], bool]]:
    """Fixed application-scenario sequences that explore the nominal
    executions: every prefix of length 8 over the states of the
    application's machine, followed by each constant tail (one sequence for
    SDF applications). Each is marked with whether the machine admits it
    (it starts in the initial state and every step is a transition); the
    analysis' nominal^w admits them all (every scenario may start and follow
    every other)."""
    scen = [a for a in model.prob.apps if a.has_scenarios]
    if not scen:
        return [({}, True)]
    if len(scen) > 1:
        raise SimError("more than one application with scenarios is outside the simulator")
    a = scen[0]
    states = list(a.transitions)
    out = []
    for pre in itertools.product(states, repeat=8):
        for tail in states:
            seq = list(pre) + [tail]
            admitted = (seq[0] == a.initial and tail in a.transitions[tail]
                        and all(seq[i + 1] in a.transitions[seq[i]] for i in range(8)))
            out.append(({a.name: seq}, admitted))
    return out


def lat_nominal(model: Model, app: str, mu: Fraction,
                release: Fraction | None) -> tuple[Fraction, Fraction]:
    """The largest lateness `t_k - k mu` of a nominal execution at the WCETs:
    over the explored sequences of the analysis' nominal^w (the due
    schedule), and over those the application's machine admits."""
    best = admitted_best = None
    for fixed, admitted in _app_sequences(model):
        tr = simulate(model, nominal_only, AppWalk(model, None, fixed),
                      Durations("wcet", Fraction(1), random.Random(0)), LAT_HORIZON,
                      release=release)
        xs = [t - k * mu for k, (_, t) in enumerate(tr.outputs[app])]
        if not xs:
            continue
        x = max(xs)
        if best is None or x > best:
            best = x
        if admitted and (admitted_best is None or x > admitted_best):
            admitted_best = x
    if best is None or admitted_best is None:
        raise SimError(f"{app}: no nominal output")
    return best, admitted_best


def mode_period(model: Model, health: str) -> Fraction:
    """The period of a health mode measured at the WCETs: the largest
    advance per iteration of any node between iterations PERIOD_FROM and
    PERIOD_TO, over the constant application-scenario sequences and their
    alternations."""
    scen = [a for a in model.prob.apps if a.has_scenarios]
    seqs = [{}]
    if scen:
        a = scen[0]
        states = list(a.transitions)
        seqs = [{a.name: [x]} for x in states if x in a.transitions[x]]
        seqs += [{a.name: [x, y] * (PERIOD_TO // 2 + 1)} for x in states for y in states
                 if x != y and y in a.transitions[x] and x in a.transitions[y]]
    best = Fraction(0)
    for fixed in seqs:
        tr = simulate(model, lambda j, lost: health, AppWalk(model, None, fixed),
                      Durations("wcet", Fraction(1), random.Random(0)), PERIOD_TO + 1)
        a_, b_ = tr.firings[PERIOD_FROM], tr.firings[PERIOD_TO]
        for v in set(a_) & set(b_):
            x = (b_[v].end - a_[v].end) / (PERIOD_TO - PERIOD_FROM)
            if x > best:
                best = x
    return best


# ---------------------------------------------------------------------------
# One row: a batch of runs
# ---------------------------------------------------------------------------
def _fr(x) -> str:
    return "" if x is None else str(Fraction(x))


_LAT_NOM: dict[tuple, tuple[Fraction, Fraction]] = {}   # per process and design, app, source


# the terms of a passing latency record: "= mu + lat(nominal*, F) - lat(nominal^w)"
_TERMS = re.compile(r"= (-?[0-9/]+) \+ (-?[0-9/]+) - (-?[0-9/]+)")


def _nominal_term(rec: dict | None) -> Fraction | None:
    m = _TERMS.search(rec.get("detail", "")) if rec else None
    return Fraction(m.group(3)) if m else None


def check_figures(check: dict, app: str, unit: str | None) -> dict:
    """The checker's exact figures that a row is compared with. `nominal`
    is the checker's lat(nominal^w), where its record states the terms of
    the latency (a record that fails on the PST does not)."""
    fig = check.get("figures", {})
    mine = [r for r in check.get("checks", []) if r.get("kind") == "latency"
            and r.get("subject", "").startswith(f"{app} on loss of ")]
    rec = None
    if unit is not None:
        rec = next((r for r in mine if r.get("subject") == f"{app} on loss of {unit}"), None)
        if rec is None:
            raise SimError(f"the check log has no latency record for {app} on loss of {unit}")
    modes = {m: Fraction(v["exact"]) for m, v in fig.get("mode_periods", {}).get(app, {}).items()}
    ref = Fraction(rec["reference"]) if rec else None
    if ref is None:
        ref = next((Fraction(r["reference"]) for r in mine), modes.get("nominal"))
    nominal = _nominal_term(rec) if rec else next(
        (x for x in map(_nominal_term, mine) if x is not None), None)
    return {"ok": bool(check.get("ok")), "L": Fraction(rec["exact"]) if rec else None,
            "lost": rec.get("output_lost") if rec else None, "mu": ref, "modes": modes,
            "nominal": nominal}


def run_row(problem: str, design: str, evaluation: str, check_log: str, app: str,
            unit: str | None, source: str, regime: str, fraction: str, seed: int,
            runs: int) -> dict:
    """Run `runs` executions of one (design, application, unit) with one
    source model and one regime, seeded by `seed`; return the row's
    measured columns."""
    model = Model(Path(problem), Path(design), Path(evaluation))
    check = json.loads(Path(check_log).read_text())
    cf = check_figures(check, app, unit)
    mu = cf["mu"]
    f = Fraction(fraction)
    release = mu if source == "time_triggered" else None
    key = (str(problem), str(design), str(evaluation), app, mu, release)
    if key not in _LAT_NOM:
        _LAT_NOM[key] = lat_nominal(model, app, mu, release)
    lat_nom, lat_nom_fsm = _LAT_NOM[key]
    # cross-checks: the period of every mode of the application at the
    # WCETs; the nominal lateness of the self-timed model (the analysis')
    measured = {m: mode_period(model, m) for m in cf["modes"]}
    periods_match = all(measured[m] == cf["modes"][m] for m in cf["modes"])
    row = {"check_ok": cf["ok"], "mu_exact": _fr(mu), "lat_nom": _fr(lat_nom),
           "lat_nom_fsm": _fr(lat_nom_fsm), "lat_nom_checker": _fr(cf["nominal"]),
           "lat_nom_match": (lat_nom == cf["nominal"]
                             if source == "self_timed" and cf["nominal"] is not None else ""),
           "mode_periods_sim": {m: _fr(x) for m, x in measured.items()},
           "periods_match": periods_match, "runs": runs}
    if unit is None:
        return {**row, **_control(model, app, mu, lat_nom, release, regime, f, seed, runs)}
    has_takeover = f"takeover_{unit}" in model.health_names()
    sim_lost = model.output_lost(app, unit)
    detectors = model.detectors(app, unit)
    L = cf["L"]
    gaps_real, gaps_due, posts, slacks, first_real = [], [], [], [], []
    late_before = no_output = skipped = 0
    for r in range(runs):
        rng = random.Random(seed * 1_000_003 + r)
        walk, dur = AppWalk(model, rng), Durations(regime, f, rng)
        first = simulate(model, nominal_only, walk, dur, 10_000, release=release,
                         stop=lambda tr, j: bool(tr.outputs[app]))
        # the window opens when the iteration of the first output has completed
        t0 = max(x.end for fs in first.firings for x in fs.values())
        t = t0 + Fraction(rng.randint(0, FAULT_GRID), FAULT_GRID) * FAULT_WINDOW * mu

        post_from = 2 if has_takeover else 1        # first post-fault iteration: lost + this

        def stop(tr, j):
            if tr.lost is None:
                return False
            if j >= tr.lost + GIVE_UP:
                return True
            p = [i for i, _ in tr.outputs[app] if i >= tr.lost + post_from]
            return bool(p) and j >= p[0] + AFTER
        tr = simulate(model, health_after(unit, has_takeover), walk, dur, 1_000_000, unit, t,
                      release, stop)
        L_it = tr.lost
        # correct outputs, indexed as the analysis counts them (the lost
        # output of the iteration of the loss does not count)
        outs = [(i, x) for i, x in tr.outputs[app] if not (i == L_it and sim_lost)]
        due = lambda k: k * mu + lat_nom                              # noqa: E731
        before = [k for k, (i, _) in enumerate(outs) if i < L_it]
        late_before += sum(outs[k][1] > due(k) for k in before)
        if not before:
            skipped += 1
            continue
        k0 = before[-1] + 1                         # first correct output after the loss
        end = next((k for k in range(k0, len(outs)) if outs[k][0] >= L_it + post_from), None)
        if end is None:
            no_output += 1
            continue
        gaps_real.append(max(outs[k][1] - outs[k - 1][1] for k in range(k0, end + 1)))
        gaps_due.append(max(outs[k][1] - due(k - 1) for k in range(k0, end + 1)))
        first_real.append(outs[k0][1] - outs[k0 - 1][1])
        later = [x for _, x in outs[end:]]
        if len(later) > 1:
            posts.append(max(b - a for a, b in zip(later, later[1:])))
        # decision slack
        lostf = tr.firings[L_it]
        marks = [fi.end for v, fi in lostf.items() if fi.ghost or v in detectors]
        if L_it + 1 < len(tr.firings) and marks:
            s_next = tr.scenarios[L_it + 1]
            s_nom = model.scenario_name("nominal", {
                a: x for a, x in model.app_scenarios(s_next).items() if x is not None})
            changed = _changed(model, s_nom, s_next)
            starts = [fi.start for v, fi in tr.firings[L_it + 1].items() if v in changed]
            if starts:
                slacks.append(min(starts) - max(marks))
    n = len(gaps_real)
    row.update({
        "L_exact": _fr(L), "output_lost_sim": sim_lost, "output_lost_checker": cf["lost"],
        "lost_rule_match": sim_lost == cf["lost"], "measured_runs": n,
        "skipped_runs": skipped, "no_output_runs": no_output, "late_before": late_before,
        "gap_real_max": _fr(max(gaps_real)) if n else "",
        "gap_real_min": _fr(min(gaps_real)) if n else "",
        "gap_real_mean": f"{float(sum(gaps_real) / n):.6g}" if n else "",
        "gap_due_max": _fr(max(gaps_due)) if n else "",
        "gap_due_min": _fr(min(gaps_due)) if n else "",
        "gap_due_mean": f"{float(sum(gaps_due) / n):.6g}" if n else "",
        "at_bound_real": sum(g == L for g in gaps_real),
        "at_bound_due": sum(g == L for g in gaps_due),
        "exceed_real": sum(g > L for g in gaps_real),
        "exceed_due": sum(g > L for g in gaps_due),
        "excess_real_max": _fr(max(gaps_real) - L) if n else "",
        "excess_due_max": _fr(max(gaps_due) - L) if n else "",
        "first_gap_real_max": _fr(max(first_real)) if n else "",
        "post_gap_max": _fr(max(posts)) if posts else "",
        "slack_min": _fr(min(slacks)) if slacks else "",
        "slack_negative": sum(x < 0 for x in slacks),
    })
    return row


def _changed(model: Model, s_nom: str, s_next: str) -> set[str]:
    """Nodes of `s_next` that fire differently from nominal operation: not
    firing there, another execution time, or other input channels."""
    if s_nom not in model.orders:
        return set(model.structure(s_next)[0])
    f0, _, in0, _, _, _ = model.structure(s_nom)
    f1, _, in1, _, _, _ = model.structure(s_next)
    out = set()
    for v in f1:
        if (v not in f0 or model.times[s_next][v] != model.times[s_nom][v]
                or {e.id for e in in1[v]} != {e.id for e in in0[v]}):
            out.add(v)
    return out


def _control(model: Model, app: str, mu: Fraction, lat_nom: Fraction,
             release: Fraction | None, regime: str, f: Fraction, seed: int, runs: int) -> dict:
    """Fault-free runs: the largest gap between outputs and the outputs
    later than the due schedule."""
    gmax, late = Fraction(0), 0
    for r in range(runs):
        rng = random.Random(seed * 1_000_003 + r)
        tr = simulate(model, nominal_only, AppWalk(model, rng), Durations(regime, f, rng),
                      CONTROL_ITERS, release=release)
        xs = [x for _, x in tr.outputs[app]]
        for k, x in enumerate(xs):
            if x > k * mu + lat_nom:
                late += 1
        if len(xs) > 1:
            gmax = max(gmax, max(b - a for a, b in zip(xs, xs[1:])))
    return {"gap_real_max": _fr(gmax), "late_before": late, "measured_runs": runs}
