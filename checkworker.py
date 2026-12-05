"""A worker process of SafeSADF's independent checker.

It imports only `safesadf.check` (it refuses to run if any other subpackage
of the tool got loaded), reads one request per line on its standard input
and answers with one line on its standard output:

    {"problem": ..., "design": ..., "evaluation": ... or null, "report": ...}
    -> {"ok": true|false, "failed": [...], "seconds": ...} or {"error": "..."}

The check log of each design is written to `report` (JSON), as `python -m
safesadf.check --json-report` writes it. A checker is kept per problem file,
so a problem is read once for many designs. It is a process of its own, as
`python -m safesadf.check` is, without one interpreter start per design;
`harness.CheckClient` starts and feeds it.
"""
from __future__ import annotations

import json
import sys
import time


def _isolated() -> None:
    loaded = sorted(m for m in sys.modules
                    if m.startswith("safesadf.") and not m.startswith("safesadf.check"))
    if loaded:
        raise SystemExit(f"checkworker: tool modules outside the checker loaded: {loaded}")


def main() -> int:
    from safesadf.check.checker import Checker
    _isolated()
    checkers: dict[str, Checker] = {}
    for line in sys.stdin:
        req = json.loads(line)
        t0 = time.perf_counter()
        try:
            checker = checkers.get(req["problem"])
            if checker is None:
                if len(checkers) > 64:
                    checkers.clear()
                checker = checkers[req["problem"]] = Checker(req["problem"])
            report = checker.check(req["design"], req.get("evaluation"))
            report.save(req["report"])
            out = {"ok": report.ok,
                   "failed": [f"{r.kind} {r.subject}: {r.detail}" for r in report.failed()],
                   "seconds": round(time.perf_counter() - t0, 4),
                   "records": len(report.records),
                   "figures": json.loads(json.dumps(report.figures, default=str))}
        except Exception as e:      # noqa: BLE001 - every failure is a verdict to report
            out = {"error": f"{type(e).__name__}: {e}"}
        _isolated()
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
