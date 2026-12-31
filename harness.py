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

Stopping. `--until 07:30` starts no run after that time. `kill <pid>` (SIGTERM)
lets the current run finish, writes its row and stops; a second `kill` stops at
once, with every process below this one. The same command continues later: only
a run that was stopped before its end is repeated, from its start. `kill -9`
leaves the processes of a search running.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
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


# ---------------------------------------------------------------------------
# Stopping
# ---------------------------------------------------------------------------
_ASKED = False                          # by the first SIGTERM
_UNTIL: datetime | None = None          # local time


def stopping() -> bool:
    """Whether no further run may start."""
    return _ASKED or (_UNTIL is not None and datetime.now() >= _UNTIL)


def next_time(text: str, now: datetime | None = None) -> datetime:
    """The next local time HH:MM."""
    now = now or datetime.now()
    t = datetime.strptime(text, "%H:%M")
    at = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def _descendants(pid: int) -> list[int]:
    """Processes below `pid`, from /proc."""
    children: dict[int, list[int]] = {}
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                parent = int((p / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError):
                continue                            # it has just ended
            children.setdefault(parent, []).append(int(p.name))
    found, todo = [], [pid]
    while todo:
        below = children.get(todo.pop(), [])
        found += below
        todo += below
    return found


def _on_term(signum: int, frame: object) -> None:
    global _ASKED
    if not _ASKED:
        _ASKED = True
        print("stop requested: the current run finishes first; "
              "a second signal stops at once", flush=True)
        return
    for pid in _descendants(os.getpid()):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    os.write(1, b"stopped at once: the current run has no row\n")
    os._exit(128 + signum)


def _timed(run: Callable[[Mapping[str, object]], Mapping[str, object]],
           task: Mapping[str, object]) -> tuple[dict, float]:
    t0 = time.perf_counter()
    measured = dict(run(task))
    return measured, round(time.perf_counter() - t0, 3)


def run_all(table: Table, tasks: Iterable[Mapping[str, object]],
            run: Callable[[Mapping[str, object]], Mapping[str, object]],
            workers: int = 1, quiet: bool = False) -> int:
    """Run every task whose key is not yet in `table` and append its row.
    A task is a mapping holding at least the key columns; `run` returns the
    measured columns. With `workers` > 1 the tasks run in that many
    processes (`run` must be a module-level function) and this process
    appends their rows as they finish. Returns the number of rows written."""
    done = table.done()
    todo = []
    for task in tasks:
        k = table.key_of(task)
        if k not in done:
            done.add(k)
            todo.append(task)
    written = 0

    def finish(task: Mapping[str, object], measured: dict, seconds: float) -> None:
        nonlocal written
        row = {**{c: task[c] for c in table.key}, **measured, **provenance(),
               "seconds": seconds}
        table.append(row)
        written += 1
        if not quiet or written % 500 == 0 or written == len(todo):
            print(f"{table.path.name}: {written}/{len(todo)} "
                  f"{dict(zip(table.key, table.key_of(task)))} done", flush=True)

    if workers <= 1 or len(todo) <= 1:
        for task in todo:
            if stopping():
                break
            finish(task, *_timed(run, task))
        return _left(table, written, len(todo))
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pending = {}
        it = iter(todo)
        for task in () if stopping() else it:             # keep the queue short
            pending[pool.submit(_timed, run, task)] = task
            if len(pending) >= 4 * workers:
                break
        while pending:
            ready, _ = wait(pending, return_when=FIRST_COMPLETED)
            for f in ready:
                task = pending.pop(f)
                finish(task, *f.result())
                nxt = None if stopping() else next(it, None)
                if nxt is not None:
                    pending[pool.submit(_timed, run, nxt)] = nxt
    return _left(table, written, len(todo))


def _left(table: Table, written: int, todo: int) -> int:
    if written < todo:
        print(f"{table.path.name}: stopped, {todo - written} run(s) left", flush=True)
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


class CheckClient:
    """The checker in a process of its own (`checkworker.py`), which imports
    nothing of the tool but `safesadf.check` and checks one design per
    request, keeping the problems it has read. One client per process of
    an experiment; `check` returns the verdict and writes the check log."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None

    def _start(self) -> subprocess.Popen:
        env = {**os.environ, "PYTHONPATH": str(paths.SAFESADF / "src")}
        return subprocess.Popen([sys.executable, str(paths.ROOT / "checkworker.py")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                env=env, cwd=paths.ROOT)

    def check(self, problem: Path, design: Path, evaluation: Path | None,
              report: Path, late: Mapping[str, Sequence[str]] | None = None) -> dict:
        """The verdict on a design; `late` adds units to the checker's late
        set of an application for the risk figure (`checkworker.py`)."""
        if self.proc is None or self.proc.poll() is not None:
            self.proc = self._start()
        report.parent.mkdir(parents=True, exist_ok=True)
        report.unlink(missing_ok=True)
        req = {"problem": str(problem), "design": str(design), "report": str(report),
               "evaluation": None if evaluation is None else str(evaluation)}
        if late:
            req["late"] = {a: sorted(u) for a, u in late.items()}
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            self.proc = None
            return {"ok": False, "failed": [], "error": "checker process ended"}
        out = json.loads(line)
        if "error" in out:
            return {"ok": False, "failed": [], **out}
        return out


_CLIENT: CheckClient | None = None


def checker() -> CheckClient:
    """The checker client of this process."""
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = CheckClient()
    return _CLIENT


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def experiments() -> dict[str, tuple[str, Callable[[], int]]]:
    """Identifier -> (one-line description, function), from the suites."""
    import exp_conf
    import exp_journal
    both = set(exp_conf.EXPERIMENTS) & set(exp_journal.EXPERIMENTS)
    if both:
        raise SystemExit(f"experiments of both suites: {sorted(both)}")
    return {**exp_conf.EXPERIMENTS, **exp_journal.EXPERIMENTS}


def main(argv: Sequence[str] | None = None) -> int:
    reg = experiments()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="experiments to run, in order")
    ap.add_argument("--list", action="store_true", help="list the experiments")
    ap.add_argument("--until", metavar="HH:MM", type=next_time,
                    help="start no run after this local time")
    a = ap.parse_args(argv)
    if a.list or not a.ids:
        for k, (desc, _) in reg.items():
            print(f"{k:6} {desc}")
        return 0
    unknown = [i for i in a.ids if i not in reg]
    if unknown:
        ap.error(f"unknown experiment(s): {', '.join(unknown)}")
    global _UNTIL
    _UNTIL = a.until
    signal.signal(signal.SIGTERM, _on_term)
    for i in a.ids:
        if stopping():
            print(f"{i}: not started")
            continue
        n = reg[i][1]()
        print(f"{i}: {n} new row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
