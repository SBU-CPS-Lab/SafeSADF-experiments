#!/usr/bin/env python3
"""Resumable experiment harness.

Every experiment writes one CSV file under `results/conf/` or
`results/journal/`, one row per finished run. A row is appended and flushed
as soon as its run finishes, and a row is identified by its key columns: an
experiment skips the runs whose rows are already present, so it can be
interrupted and resumed. To run something again, delete its rows (or the
file).

Every row carries its provenance (`PROVENANCE`): the SafeSADF commit and
whether its checkout had local changes, the SDF3 commit, the wall-clock
seconds of the run and when it finished (UTC). Rows of designs carry the
verdict of SafeSADF's independent checker (`check_design`), which runs in a
process of its own; `make_macros.py` turns a design row into a number only
when that verdict is a pass. Rows that are not designs (a hand-built model,
a closed-form grid) say in `validated_by` what they were checked against.

    python3 harness.py --list
    python3 harness.py s0
    nohup python3 harness.py c1 > results/logs/c1.log 2>&1 &     # longer runs
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

import paths

PROVENANCE = ["tool_commit", "tool_dirty", "sdf3_commit", "seconds", "finished"]


# ---------------------------------------------------------------------------
# CSV convention
# ---------------------------------------------------------------------------
class Table:
    """One results CSV: key columns, then the measured columns, then the
    provenance. The header of an existing file must equal `fields`, so that
    rows of different layouts never share a file."""

    def __init__(self, path: Path, key: Sequence[str], measured: Sequence[str]):
        self.path = path
        self.key = list(key)
        self.fields = self.key + [c for c in measured if c not in key] + PROVENANCE
        if path.exists():
            with path.open(newline="") as f:
                header = next(csv.reader(f), None)
            if header is not None and header != self.fields:
                raise SystemExit(f"{path}: header {header} differs from {self.fields}; "
                                 "move the file away or change the experiment")

    def done(self) -> set[tuple[str, ...]]:
        """Keys of the rows already present."""
        if not self.path.exists():
            return set()
        with self.path.open(newline="") as f:
            return {tuple(r[k] for k in self.key) for r in csv.DictReader(f)}

    def key_of(self, row: Mapping[str, object]) -> tuple[str, ...]:
        return tuple(str(row[k]) for k in self.key)

    def append(self, row: Mapping[str, object]) -> None:
        unknown = set(row) - set(self.fields)
        if unknown:
            raise ValueError(f"{self.path.name}: columns not in the header: {sorted(unknown)}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.fields)
            if new:
                w.writeheader()
            w.writerow({k: _cell(row.get(k, "")) for k in self.fields})
            f.flush()
            os.fsync(f.fileno())

    def rows(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        with self.path.open(newline="") as f:
            return list(csv.DictReader(f))


def _cell(v: object) -> str:
    if isinstance(v, Fraction):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, sort_keys=True, default=str)
    return str(v)


def run_all(table: Table, tasks: Iterable[Mapping[str, object]],
            run: Callable[[Mapping[str, object]], Mapping[str, object]]) -> int:
    """Run every task whose key is not yet in `table` and append its row.
    A task is a mapping holding at least the key columns; `run` returns the
    measured columns. Returns the number of rows written."""
    done = table.done()
    written = 0
    for task in tasks:
        k = table.key_of(task)
        if k in done:
            continue
        t0 = time.perf_counter()
        measured = run(task)
        row = {**{c: task[c] for c in table.key}, **measured,
               **provenance(), "seconds": round(time.perf_counter() - t0, 3)}
        table.append(row)
        done.add(k)
        written += 1
        print(f"{table.path.name}: {dict(zip(table.key, k))} done", flush=True)
    return written


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------
def git_state(repo: Path) -> tuple[str, bool]:
    """Commit and dirtiness of a checkout; ("unknown", True) outside git."""
    try:
        commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip()
        status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                                 "--untracked-files=no"], check=True,
                                capture_output=True, text=True).stdout
        return commit, bool(status.strip())
    except (OSError, subprocess.CalledProcessError):
        return "unknown", True


def sdf3_commit() -> str:
    if paths.SDF3_BUILD_INFO.exists():
        for line in paths.SDF3_BUILD_INFO.read_text().splitlines():
            if line.startswith("commit"):
                return line.split()[1]
    return "unknown"


_PROV: dict[str, object] | None = None


def provenance() -> dict[str, object]:
    """Provenance columns of a row; the commits are read once per process."""
    global _PROV
    if _PROV is None:
        commit, dirty = git_state(paths.SAFESADF)
        _PROV = {"tool_commit": commit, "tool_dirty": dirty, "sdf3_commit": sdf3_commit()}
    return {**_PROV, "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


# ---------------------------------------------------------------------------
# Independent checker
# ---------------------------------------------------------------------------
def check_design(problem: Path, design: Path, evaluation: Path | None, report: Path,
                 timeout: int = 600) -> dict:
    """Run SafeSADF's independent checker on a design (and the evaluation file
    that reports its figures) in a process of its own, and return its JSON
    report (`ok`, `failed`, `figures`, `checks`). The report is the
    checker's verdict; nothing is re-checked here."""
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", "safesadf.check", "--problem", str(problem),
           "--design", str(design), "--json-report", str(report), "--quiet"]
    if evaluation is not None:
        cmd += ["--evaluation", str(evaluation)]
    env = {**os.environ, "PYTHONPATH": str(paths.SAFESADF / "src")}
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    if report.exists():
        return json.loads(report.read_text())
    return {"ok": False, "failed": -1, "figures": {}, "checks": [],
            "error": (proc.stderr or proc.stdout).strip()[-2000:]}


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def experiments() -> dict[str, tuple[str, Callable[[], int]]]:
    """Identifier -> (one-line description, function), from the suites."""
    import exp_conf
    return dict(exp_conf.EXPERIMENTS)


def main(argv: Sequence[str] | None = None) -> int:
    reg = experiments()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="experiments to run, in order")
    ap.add_argument("--list", action="store_true", help="list the experiments")
    a = ap.parse_args(argv)
    if a.list or not a.ids:
        for k, (desc, _) in reg.items():
            print(f"{k:6} {desc}")
        return 0
    unknown = [i for i in a.ids if i not in reg]
    if unknown:
        ap.error(f"unknown experiment(s): {', '.join(unknown)}")
    for i in a.ids:
        n = reg[i][1]()
        print(f"{i}: {n} new row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
