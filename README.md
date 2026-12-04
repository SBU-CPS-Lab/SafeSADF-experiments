# SafeSADF experiments

Scripts, inputs and raw results of the experiments of two papers on
[SafeSADF](https://github.com/SBU-CPS-Lab/SafeSADF), which models safety
architecture patterns as scenarios of scenario-aware dataflow, analyses
mapped designs and searches for designs:

- a conference paper on the modelling and the analysis (no search), whose
  numbers are generated into `generated/conf/`;
- a journal paper on the search, whose numbers are generated into
  `generated/journal/`.

A git tag marks the state of this repository behind each submission.

You can inspect the raw results without running anything (`results/`), turn
them into the macros, tables and plot data of the papers (`generated/`) in
seconds, or run any experiment again.

## Repository layout

| Path | Content |
|---|---|
| `SafeSADF/` | SafeSADF (submodule), at the version the results were produced with |
| `SafeDSE/` | [SafeDSE](https://github.com/SBU-CPS-Lab/SafeDSE) v1.0.0 (submodule): its proven optima are the reference for the static special case |
| `paths.py` | locations shared by the scripts; `SAFESADF` and `SAFEDSE` point at other checkouts |
| `harness.py` | the CSV convention, provenance of every row, the call of the independent checker, the command line |
| `exp_conf.py` | the experiments of the conference paper |
| `make_macros.py` | `results/` to `generated/conf/` and `generated/journal/` |
| `record_env.py` | `results/env.txt`: machine, versions, commits |
| `inputs/` | inputs made for the experiments, each file with its source |
| `PARAMETERS.md` | the source of every input parameter |
| `results/conf/`, `results/journal/` | raw results, one CSV per experiment |
| `generated/conf/`, `generated/journal/` | `results-macros.tex`, `data/` (plot data), `tables/` |

## Setup

Requirements: Linux, Python 3.12 or later, and for SDF3 git, CMake 3.22 or
later, make, a C++17 compiler and network access (see
[SafeSADF's usage notes](https://github.com/SBU-CPS-Lab/SafeSADF/blob/main/docs/usage.md)).

```bash
git clone --recurse-submodules https://github.com/SBU-CPS-Lab/SafeSADF-experiments.git
cd SafeSADF-experiments
SafeSADF/tools/build_sdf3.sh             # SDF3 into SafeSADF/third_party/sdf3, about 4 min
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The tool is not installed: `paths.py` puts `SafeSADF/src` on the import path,
so the submodule (or the checkout named by `SAFESADF`) is always the one
used. Every result row records the SafeSADF commit, whether that checkout had
local changes, and the SDF3 commit.

## Regenerate the paper inputs from the stored results

```bash
.venv/bin/python make_macros.py          # generated/conf/, generated/journal/
```

Every number of a paper is a macro of `results-macros.tex`; none is typed by
hand. `make_macros.py` prints a WARNING, and exits with status 1, for every
row it leaves out and for every row produced from a tool checkout with local
changes.

## Run the experiments again

Every experiment writes one CSV row per finished run (append and flush) and
skips rows already present, so it can be interrupted and resumed; delete a
CSV, or its rows, to run them again. Runs longer than a few minutes are best
started detached, for example
`nohup .venv/bin/python harness.py c1 > results/logs/c1.log 2>&1 &`.

```bash
.venv/bin/python harness.py --list       # the experiments
.venv/bin/python harness.py s0           # one or more, in order
.venv/bin/python record_env.py           # after a change of machine or versions
```

| Experiment | Command | Output | Paper | Time |
|---|---|---|---|---|
| S0: duplex standby model under three fault hypotheses | `harness.py s0` | `results/conf/s0_duplex.csv` | conference | seconds |

## Validation of the results

- **Designs.** Every design that a paper reports passes SafeSADF's
  independent checker, which shares no code with the tool's decoder and
  evaluator, recomputes every figure exactly from the input files and the
  design file, and compares it with the figures the tool reported. The
  verdict is the row's `check_ok`; a design without a pass never becomes a
  number.
- **Models that are not designs** (a model built by hand, a grid of closed
  forms) say in `validated_by` what they were checked against: `exact`
  means that SDF3's figures lie within its tolerance of SafeSADF's exact
  max-plus analysis in rational arithmetic, computed on the model written
  independently in this repository.

## Results

| File | Content |
|---|---|
| `results/conf/s0_duplex.csv` | S0: per model the throughput and the period of every scenario, from SDF3 and exact |
| `results/env.txt` | machine, Python and packages, SafeSADF, SafeDSE and SDF3 commits, MiniZinc and its solvers |

Every CSV ends with the provenance columns `tool_commit`, `tool_dirty`,
`sdf3_commit`, `seconds` (wall clock of the run) and `finished` (UTC).

## License

BSD 3-Clause, see [LICENSE](LICENSE). The submodules have their own licenses;
SDF3 (GNU GPL version 3) is built separately and is not part of this
repository, see [NOTICE](NOTICE).
