"""Locations shared by the experiment scripts.

SafeSADF and SafeDSE are the git submodules `SafeSADF/` and `SafeDSE/` of
this repository, pinned at the versions the results were produced with. The
environment variables SAFESADF and SAFEDSE point at other checkouts instead,
for example a working copy of the tool during its development; every result
row records the commit it was produced with.

Importing this module puts `$SAFESADF/src` first on `sys.path`, so `import
safesadf` always loads the checkout chosen here and the tool is not
installed into the environment. SafeSADF finds SDF3 in
`$SAFESADF/third_party/sdf3/bin` (built by `$SAFESADF/tools/build_sdf3.sh`)
unless SAFESADF_SDF3_BIN names another directory.

The submodule directories are capitalised so that `SafeSADF/` cannot be
mistaken for the Python package `safesadf`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SAFESADF = Path(os.environ.get("SAFESADF", ROOT / "SafeSADF")).resolve()
SAFEDSE = Path(os.environ.get("SAFEDSE", ROOT / "SafeDSE")).resolve()

INPUTS = ROOT / "inputs"
RESULTS = ROOT / "results"
CONF_RESULTS = RESULTS / "conf"
JOURNAL_RESULTS = RESULTS / "journal"
ENV = {"conf": RESULTS / "env.txt", "journal": JOURNAL_RESULTS / "env.txt"}   # record_env.py
TMP = RESULTS / "tmp"          # scratch files, not tracked
LOGS = RESULTS / "logs"        # logs of detached runs, not tracked
RUNS = ROOT / "runs"           # raw result directories of search runs, not tracked

GENERATED = ROOT / "generated"
CONF_OUT = GENERATED / "conf"
JOURNAL_OUT = GENERATED / "journal"

SDF3_BIN = Path(os.environ.get("SAFESADF_SDF3_BIN", SAFESADF / "third_party" / "sdf3" / "bin"))
SDF3_BUILD_INFO = SDF3_BIN.parent / "BUILD_INFO"

if not (SAFESADF / "src" / "safesadf").is_dir():
    raise SystemExit(f"SafeSADF not found in {SAFESADF}: run `git submodule update --init` "
                     "or set SAFESADF to a checkout of the tool")
_src = str(SAFESADF / "src")
if _src not in sys.path:
    sys.path.insert(0, _src)
