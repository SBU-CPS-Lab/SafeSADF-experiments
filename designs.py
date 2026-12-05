"""Designs of the conference experiments, built with SafeSADF's own
composition (`compose`, `scenario_orders`), not with the decoder.

A design is given by a pattern choice (pattern and variant per protected
actor), a binding of the active nodes to core slots, a static order per
slot (`base`, restricted to each health scenario by `scenario_orders`) and
the mode of every used core. Every core is provisioned to the highest SIL
that its nodes require (a pattern component carries its owner's SIL), so
that no SIL is bought that no node needs.

Roles are classed for the layouts of the experiments:

- *channels*: the owner and every role that computes the protected
  function: those with the owner's WCET key (replicas, spares, standby
  channels), the diverse alternate and the reduced fallback;
- *monitors*: every other role (detector, voter, checker, selector,
  executive, acceptance test);
- *spares*: the channels that do not deliver in nominal operation (the
  duplex's backup, the standby pair of the dual 2-of-2, the fallback).
"""
from __future__ import annotations

import functools
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from safesadf.design import CoreConfig, Design, PatternChoice
from safesadf.model import load_problem
from safesadf.model.problem import Problem
from safesadf.patterns import superpose
from safesadf.patterns.modes import compose, scenario_orders
from safesadf.patterns.superpose import Superposition

CHANNEL_ROLES = {"owner", "backup", "replica", "replica_2", "replica_3", "primary_b",
                 "standby_a", "standby_b", "alternate", "fallback"}
SPARE_ROLES = {"backup", "standby_a", "standby_b", "fallback"}


@functools.lru_cache(maxsize=64)
def problem_of(path: str) -> tuple[Problem, Superposition]:
    p = load_problem(path)
    return p, superpose(p)


@dataclass(frozen=True)
class Active:
    """The active graph of one application under a pattern choice."""
    app: str
    nodes: tuple[str, ...]                         # in a topological order
    preds: Mapping[str, frozenset[str]]            # zero-token predecessors
    role: Mapping[str, tuple[str, str]]            # node -> (actor, role)
    apart: tuple[tuple[str, str], ...]             # pairs that must not share a card
    sil: Mapping[str, int]                         # node -> required SIL

    def ancestors(self) -> dict[str, frozenset[str]]:
        """Transitive zero-token predecessors of every node."""
        anc: dict[str, frozenset[str]] = {}
        for n in self.nodes:
            s: set[str] = set()
            for q in self.preds[n]:
                s |= {q} | anc[q]
            anc[n] = frozenset(s)
        return anc

    def of_class(self, cls: set[str]) -> list[str]:
        return [n for n in self.nodes if self.role[n][1] in cls]


def active(problem: str | Path, app: str, choice: Mapping[str, str]) -> Active:
    """The active graph of `app` when each actor uses the pattern of
    `choice` (actor -> pattern id)."""
    p, sup = problem_of(str(problem))
    s = sup.application(app)
    g = s.active_graph(choice)
    names = [a.name for a in g.actors]
    preds = {n: frozenset(c.src for c in g.channels
                          if c.dst == n and c.initial_tokens == 0 and c.src != n) for n in names}
    order: list[str] = []
    todo = list(names)
    while todo:
        n = next(n for n in todo if preds[n] <= set(order))
        order.append(n)
        todo.remove(n)
    role = {n: (n, "owner") for n in names}
    for (actor, pattern, r), node in s.role_nodes.items():
        if node in names and choice.get(actor) == pattern:
            role[node] = (actor, r)
    apart = tuple((x.u, x.v) for x in s.active_placements(choice)
                  if x.relation in ("DIFFERENT", "DIFFERENT_FCR"))
    sil = {n: p.required_sil(app, role[n][0]) for n in names}
    return Active(app, tuple(order), preds, role, apart, sil)


def build(problem: str | Path, act: Active, patterns: Mapping[str, tuple[str, str]],
          base: Mapping[int, Sequence[str]], modes: Mapping[int, str] | None = None) -> Design:
    """The design: `patterns` maps every actor to (pattern, variant), `base`
    every used slot to its static order of (unqualified) node names."""
    p, sup = problem_of(str(problem))
    app = act.app
    choice = {f"{app}.{a}": PatternChoice(pat, var) for a, (pat, var) in patterns.items()}
    qbase = {s: [f"{app}.{n}" for n in order] for s, order in base.items()}
    binding = {n: s for s, order in qbase.items() for n in order}
    health = compose(p, choice, binding, superposition=sup)
    cores = {s: CoreConfig((modes or {}).get(s, "default"),
                           max(act.sil[n] for n in base[s])) for s in base}
    return Design(choice, cores, scenario_orders(health, qbase), problem=p.name)


def topological_base(act: Active, binding: Mapping[str, int]) -> dict[int, list[str]]:
    """Per slot, its nodes in the topological order of the graph."""
    base: dict[int, list[str]] = {}
    for n in act.nodes:
        base.setdefault(binding[n], []).append(n)
    return dict(sorted(base.items()))


def meets_placement(act: Active, binding: Mapping[str, int]) -> bool:
    return all(binding[u] != binding[v] for u, v in act.apart)


def set_partitions(items: Sequence[str], most: int) -> Iterator[list[list[str]]]:
    """Every partition of `items` into at most `most` blocks, each once
    (blocks in the order of their first item)."""
    def rec(i: int, blocks: list[list[str]]) -> Iterator[list[list[str]]]:
        if i == len(items):
            yield [list(b) for b in blocks]
            return
        for b in blocks:
            b.append(items[i])
            yield from rec(i + 1, blocks)
            b.pop()
        if len(blocks) < most:
            blocks.append([items[i]])
            yield from rec(i + 1, blocks)
            blocks.pop()
    yield from rec(0, [])


def linear_extensions(nodes: Sequence[str], anc: Mapping[str, frozenset[str]]
                      ) -> Iterator[list[str]]:
    """Every order of `nodes` in which each node follows its ancestors
    among them."""
    def rec(placed: list[str], rest: list[str]) -> Iterator[list[str]]:
        if not rest:
            yield list(placed)
            return
        for n in rest:
            if any(a in rest for a in anc[n]):
                continue
            placed.append(n)
            yield from rec(placed, [r for r in rest if r != n])
            placed.pop()
    yield from rec([], list(nodes))


def canonical(base: Mapping[int, Sequence[str]]) -> str:
    """A text form of a binding with its orders: slots separated by `|`,
    nodes in order separated by `,`."""
    return "|".join(",".join(base[s]) for s in sorted(base))
