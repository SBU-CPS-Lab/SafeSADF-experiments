#!/usr/bin/env python3
"""Record the environment of the experiments in `results/env.txt`.

Machine, operating system, Python and its packages, the commits of SafeSADF,
SafeDSE and SDF3, and MiniZinc with its solvers (used for SafeDSE's exact
reference). Run it on the machine that produces the results, after a change
of any of these; `make_macros.py` reads the machine description from it.
The two papers use different versions of SafeSADF, so the journal suite has
a file of its own, `results/journal/env.txt`.

    python3 record_env.py            # conference
    python3 record_env.py journal    # journal
"""
from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime, timezone

import paths
from harness import git_state

C = {**os.environ, "LC_ALL": "C"}     # dates and numbers in the C locale


def sh(cmd: list[str]) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=C, timeout=60)
        return (p.stdout or p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"unavailable ({e.__class__.__name__})"


def os_release() -> str:
    try:
        for line in open("/etc/os-release"):
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "unknown"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paper", nargs="?", choices=("conf", "journal"), default="conf")
    paper = ap.parse_args(argv).paper
    lscpu = {k.strip(): v.strip() for k, _, v in
             (line.partition(":") for line in sh(["lscpu"]).splitlines())}
    mem = next((line.split()[1] for line in open("/proc/meminfo")
                if line.startswith("MemTotal")), "0")
    tool, tool_dirty = git_state(paths.SAFESADF)
    dse, dse_dirty = git_state(paths.SAFEDSE)
    dse_tag = sh(["git", "-C", str(paths.SAFEDSE), "describe", "--tags", "--always"])
    sdf3 = paths.SDF3_BUILD_INFO.read_text().strip() if paths.SDF3_BUILD_INFO.exists() \
        else "not built"
    lines = [
        "# Environment of the experiments",
        "",
        f"recorded: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
        "## Machine",
        f"os: {platform.system()} {platform.release()} {platform.machine()} ({os_release()})",
        f"CPU model: {lscpu.get('Model name', 'unknown')}",
        f"CPU(s): {lscpu.get('CPU(s)', 'unknown')}",
        f"Thread(s) per core: {lscpu.get('Thread(s) per core', 'unknown')}",
        f"MemTotal: {mem} kB ({int(mem) / 2**20:.1f} GiB)",
        "",
        "## Python",
        f"Python {platform.python_version()}",
        sh([sys.executable, "-m", "pip", "freeze", "--all"]),
        "",
        "## SafeSADF",
        f"commit {tool}{' (local changes)' if tool_dirty else ''}",
        "",
        "## SafeDSE",
        f"commit {dse} ({dse_tag}){' (local changes)' if dse_dirty else ''}",
        "",
        "## SDF3 (BUILD_INFO of the build SafeSADF uses)",
        sdf3,
        "",
        "## MiniZinc",
        sh(["minizinc", "--version"]),
        sh(["minizinc", "--solvers"]),
    ]
    out = paths.ENV[paper]
    out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    # never record the local user's home directory in a public file
    text = text.replace(str(paths.ROOT), "<repository>").replace(os.path.expanduser("~"), "~")
    out.write_text(text)
    print(f"wrote {out.relative_to(paths.ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
