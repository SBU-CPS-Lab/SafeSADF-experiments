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
| `exp_conf.py` | the experiments of the conference paper (registry; S0) |
| `conf_library.py` | C1 (pattern library on small graphs) and C2 (risk figure) |
| `conf_iec.py`, `iec61508.py` | C3 and the closed forms of IEC 61508-6 it is compared with |
| `conf_case.py` | C4 (the UAV case study: pattern and mapping alternatives) |
| `conf_split.py` | the PFH of two case-study designs (the published one and the safest of its cost) split by fault unit and application |
| `conf_dropped.py` | the case study's losses that leave an application scenario without output, and the risk figure under the rule that counts them as late |
| `conf_dtmc.py`, `dtmc.py` | C5 and the single discrete-time Markov chain of timing and failures it compares the two-layer risk figure with |
| `conf_scaling.py` | C6 (cost of the analysis) |
| `conf_extra.py` | further checks of the conference results: the unprotected chain and the split of the PFH, peak memory, cold against hot over random WCET tables |
| `conf_exec.py`, `exec_sim.py` | execution check of the takeover latency: designs, tasks and rows; the discrete-event execution of a design's static orders with a lost fault unit, which imports nothing from SafeSADF |
| `exp_journal.py` | the experiments of the journal paper (registry; the check of the least periods) |
| `journal_inputs.py` | writes `inputs/journal/`: time tables, safety specifications, period bounds and process safety times |
| `journal_problems.py` | the problem files of the journal experiments, written at run time to `results/tmp/`; SafeDSE's instances and generated graphs |
| `journal_pilot.py` | what an evaluation costs, one short run per instance and arm of the journal experiments; no result of the paper |
| `designs.py` | designs built with SafeSADF's composition: layouts, bindings, static orders |
| `problems.py` | the problem files of the experiments, written at run time to `results/tmp/` |
| `checkworker.py` | the independent checker in a process of its own, fed one design per line (optionally with units to count as late in the risk figure) |
| `derive_sdf3.py` | inputs derived from SDF3's testbench at run time, into `build/` |
| `make_macros.py` | `results/` to `generated/conf/` and `generated/journal/` |
| `record_env.py` | `results/env.txt` (conference) and `results/journal/env.txt` (journal): machine, versions, commits |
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

C5 also needs [PRISM](https://www.prismmodelchecker.org) 4.8 (GPL-2, needs
Java) in `build/prism`, which is not tracked (tarball SHA-256
`914fd3ca1ba3670080a61f068ecadfaf3e5af3a371f8b9ca71f6f46f385a154a`):

```bash
mkdir -p build && cd build
curl -LO https://github.com/prismmodelchecker/prism/releases/download/v4.8/prism-4.8-linux64-x86.tar.gz
tar xzf prism-4.8-linux64-x86.tar.gz && mv prism-4.8-linux64-x86 prism
(cd prism && ./install.sh) && cd ..
```

The two papers use different versions of SafeSADF. The branch `main` pins the
commit of the conference results (`results/env.txt`); the branch `journal`
pins the tag `v0.1.0` (`results/journal/env.txt`). After changing the branch,
run `git submodule update`. SDF3 is the same for both, so its build stays.

The tool is not installed: `paths.py` puts `SafeSADF/src` on the import path,
so the submodule (or the checkout named by `SAFESADF`) is always the one
used. Every result row records the SafeSADF commit, whether that checkout had
local changes, and the SDF3 commit.

## Regenerate the paper inputs from the stored results

```bash
.venv/bin/python make_macros.py          # generated/conf/, generated/journal/
.venv/bin/python make_macros.py journal  # one of them
```

Every number of a paper is a macro of `results-macros.tex`; none is typed by
hand. `\resSetupExperimentsCommit` names the last commit of this repository that
changed anything outside `generated/`: the generated files are committed
after the scripts and results they come from, so running `make_macros.py` at
that commit, or at the commit of the generated files, reproduces them. `make_macros.py` prints a WARNING, and exits with status 1, for every
row it leaves out and for every row produced from a tool checkout with local
changes.

## Run the experiments again

Every experiment writes one CSV row per finished run (append and flush) and
skips rows already present, so it can be interrupted and resumed; delete a
CSV, or its rows, to run them again. Runs longer than a few minutes are best
started detached, for example
`nohup .venv/bin/python harness.py c1 > results/logs/c1.log 2>&1 &`.

To run only while the machine is free, add `--until 07:30`: no run starts
after that local time. `kill <pid>` lets the current run finish and then
stops; a second `kill` stops at once and ends the processes of the search too
(`kill -9` leaves them running). The same command continues later: finished
rows are kept, and only a run that was stopped before its end is repeated,
from its start and with its seed.

```bash
.venv/bin/python harness.py --list       # the experiments
.venv/bin/python harness.py s0           # one or more, in order
.venv/bin/python record_env.py           # after a change of machine or versions; `journal` for the journal's file
.venv/bin/python journal_inputs.py --check   # inputs/journal/ against the script that writes it
```

| Experiment | Command | Output | Paper | Time |
|---|---|---|---|---|
| S0: duplex standby model under three fault hypotheses | `harness.py s0` | `results/conf/s0_duplex.csv` | conference | seconds |
| C1a: every record and variant of the pattern library on the reference chain | `harness.py c1a` | `results/conf/c1a_library.csv` | conference | seconds |
| C1b: two protected actors, every binding onto 2 to 4 cards | `harness.py c1b` | `results/conf/c1b_pairs.csv` | conference | about 4 min (7 processes) |
| C2: risk figure over coverage, common cause, failure rate and process safety time | `harness.py c2` | `results/conf/c2_anchor.csv`, `c2_designs.csv`, `c2_risk.csv` | conference | about 25 min (7 processes) |
| C3: risk figure against IEC 61508-6's closed forms | `harness.py c3` | `results/conf/c3_iec.csv` | conference | about 1 min (7 processes) |
| C4: UAV case study, every pattern and mapping alternative of a binding family, risk at three process safety times | `harness.py c4` | `results/conf/c4_anchor.csv`, `c4_designs.csv`, `c4_risk.csv` | conference | about 2 h (7 processes) |
| C5: two-layer risk figure against one stochastic model of timing and failures | `harness.py c5` | `results/conf/c5_two_layer.csv`, `c5_prism.csv`, `c5_dtmc.csv` | conference | about 5 min (one process: it measures time) |
| C6: cost of the analysis against protected actors and fault units | `harness.py c6` | `results/conf/case_split.csv` | Split: per design and reading the parts of the PFH of each application by source state, cause and fault unit, the late units, the evaluator's and the checker's PFH per application, the check verdict |
| `results/conf/c6_scaling.csv` | conference | about 15 min (one process: it measures time) |
| Risk split: the unprotected chain at the reference point of C2, and the PFH of the unprotected chain and of the cold duplex split by the state a dangerous failure leaves from | `harness.py risk_split` | `results/conf/risk_baseline.csv`, `risk_split.csv` | conference | seconds |
| Peak memory of the largest models of C6, each in a process of its own under `/usr/bin/time -v` | `harness.py peak_memory` | `results/conf/peak_memory.csv` | conference | about 10 min (one process) |
| WCET sweep: cold against hot on two protected actors over eight random WCET tables | `harness.py wcet_sweep` | `results/conf/wcet_sweep.csv` | conference | about 12 min (7 processes) |
| Split: the PFH of the published case-study design and of the safest design of its cost by fault unit and application, without a PST and at PST 50 under the rule | `harness.py case_split` | `results/conf/case_split.csv` | conference | seconds |
| Execution check: the takeover latency against executions of the static orders with execution times below the WCETs and a fault unit lost at a random instant | `harness.py ec2` | `results/conf/ec2_exec.csv` | conference | about 3 min (7 processes) |
| Dropped outputs: per C4 design the losses that leave a scenario of `uav` without output, and the risk figure where the rule (such a loss is late at every PST) changes the late units | `harness.py c4_dropped` | `results/conf/c4_dropped.csv`, `c4_dropped_risk.csv` | conference | about 15 min (7 processes) |
| Least periods: a design with every replica firing that reaches the lower bound on the period, per application of `inputs/journal/` | `harness.py least_period` | `results/journal/least_period.csv` | journal (inputs) | minutes (8 processes, alone) |
| Pilot: time per evaluation, feasible share and share of SDF3 per journal instance and arm; three solves of SafeDSE's exact model | `harness.py journal_pilot` | `results/journal/pilot.csv`, `pilot_cpsat.csv` | none (budgets) | about 2 h (8 processes, alone: it measures time) |

C1b reads nothing of C1a; C2 reads C1b's rows (its design set), so it runs
after C1b. The WCET sweep runs C1b's bindings (the same variant on both
actors, hot and cold) on other WCET tables. The memory runs reuse C6's row
function and compare their figures with C6's rows. C4 checks every design before it computes the risk rows, and
stops if one fails. `c4_dropped` reads C4's design rows, so it runs after
C4; it stops if its two ways of finding the losses disagree on a design. C5 and C6 measure solve times: run them alone. C6 measures wall-clock times: run it alone on the machine. C6
needs SDF3's source checkout (`SafeSADF/third_party/sdf3/src`), from which
`derive_sdf3.py` derives the `mp3decoder` inputs into `build/`.

## Validation of the results

- **Designs.** Every design that a paper reports passes SafeSADF's
  independent checker, which shares no code with the tool's decoder and
  evaluator, recomputes every figure exactly from the input files and the
  design file, and compares it with the figures the tool reported. The
  verdict is the row's `check_ok`; a design without a pass never becomes a
  number.
  The checker runs in a process of its own (`checkworker.py`), which loads
  nothing of the tool but `safesadf.check`, reads each problem once and
  writes the check log of every design (`runs/`, not tracked).
- **Risk figures** (C2, C3, C4, C5, C6) are recomputed by the checker by its own
  method (uniformisation in decimal arithmetic) and compared with the
  evaluator's. A C2 row whose process safety time lies below a takeover
  latency of its design misses that PST on purpose: the checker then fails
  the `latency` record of exactly the units that the evaluator reports as
  late, and the row counts only if that is all it fails (its `risk` record
  passed).
- **Bindings that are not designs** (C1b, `status=no_design:spare_never_fires`):
  a cold spare that fires in no health scenario, because the loss it would
  take over from also stops the application. A design file cannot bind such
  a node; these bindings are counted, not analysed.
- **Takeover latencies.** SDF3 measures a latency against the nominal
  period it computed, six digits, raised by 1e-5; the figure carries that
  reference's excess over the exact period twice. The checker allows it
  (SafeSADF's `latency_tolerance`, from the reference the evaluation file
  states) on top of 2e-5 for SDF3's digits, and fails a reference that is
  not within the tolerance of the exact period.
- **Losses that leave a scenario without output** (`c4_dropped`). SafeSADF
  gives an application with scenarios a takeover latency when some
  post-fault scenario has an output; in the case study the loss of the card
  of Log and Shar leaves `lo` without one, and the figure comes from `hi`
  alone. These losses are found twice, from SafeSADF's health and group
  models (the test of its latency query) and from a rule on the inputs
  (Shar, `lo`'s only sink, on a channel card), and the row counts only when
  both agree. Under the rule of `PARAMETERS.md` (late at every PST) the risk
  figure is computed with the late units given, by the evaluator's risk
  chain and by the checker, which checks the design in full and computes
  its own figure with these units added to its late set
  (`checkworker.py`); the two must agree within 1E-09 relative, and where
  C4 already computed a figure for the same late units of the design the
  new one must equal it.
- **The split by fault unit** (`case_split`). Each design is analysed and
  checked once; the chain of every application is built with the late units
  of the reading, and its parts must add up to the chain's rate out of
  `nominal` and to the chain's figure. A row counts when the checker passes
  the design and its figure per application (computed with the same late
  units added to its late set, without the evaluation file) equals the sum
  of the parts within 1E-09 relative.
- **The single model of C5** (`dtmc.py`) shares no code with SafeSADF's risk
  figure; its scenarios are written here and their max-plus matrices come
  from SafeSADF's exact analysis, whose periods and latencies it reproduces
  (C5's rows record them; `make_macros.py` compares them with the checker's).
  It is solved by repeated squaring in 50-digit decimal arithmetic with an
  error bound; where the mission has at most 1E5 steps, forward iteration
  must agree within the bound; at the accelerated points of at most 5E7
  steps PRISM 4.8 must agree within 1E-6 relative (`validated_by=prism`,
  else `exact`).
- **The execution check** (`exec_sim.py`) imports nothing from SafeSADF
  (`conf_exec.independent` checks its imports and a fresh interpreter). It
  reads the problem, the design, the evaluation file and the check log with
  readers of its own and builds the graph of every scenario itself. A row
  counts when its design passed the checker (as the C2 rows: a design that
  misses its PST fails only the `latency` records of its late units), the
  period of every health mode that the simulator measures at the WCETs
  equals the checker's exact period, the simulator's rule for the output of
  the iteration of the loss gives the checker's `output_lost`, its nominal
  lateness of the self-timed model (the due schedule) equals the checker's
  (SDF3's where the checker's record does not state it), and no output
  before the fault comes later than the due schedule.
- **Models that are not designs** (a model built by hand, a grid of closed
  forms) say in `validated_by` what they were checked against: `exact`
  means that SDF3's figures lie within its tolerance of SafeSADF's exact
  max-plus analysis in rational arithmetic, computed on the model written
  independently in this repository; `closed_form` (C3) that the figure is
  compared with IEC 61508-6's closed form, and C3's rows pass the checker
  as well.

## Results

| File | Content |
|---|---|
| `results/conf/s0_duplex.csv` | S0: per model the throughput and the period of every scenario, from SDF3 and exact |
| `results/conf/c1a_library.csv` | C1a: per record and variant the period of every health mode (SDF3 and exact), the guaranteed period, the takeover latency per fault unit, cards, costs, the check verdict and the times |
| `results/conf/c1b_pairs.csv` | C1b: per pair of variants and binding (with its static orders, `\|` between cards) the same columns, whether a spare shares a card with the other actor or with other work, or `no_design` |
| `results/conf/c2_anchor.csv` | C2: SafeSADF's own risk example and its documented PFH |
| `results/conf/c2_designs.csv` | C2: the design set with its exact latencies, checked without rates |
| `results/conf/c2_risk.csv` | C2: per design, spare mode, coverage, beta, failure rate and process safety time the PFH, F_unsafe(T), F_safe(T), the late units, the checker's PFH and verdict |
| `results/conf/c3_iec.csv` | C3: per architecture and grid point the chain's PFH, the closed form, the relative deviation, the checker's PFH and verdict |
| `results/conf/c4_anchor.csv` | C4: the case study's design on SafeSADF's problem and on C4's, against its documented figures |
| `results/conf/c4_designs.csv` | C4: per pattern and variant of Avoid and Stab and binding (`\|` between cards, io card first) the periods per health mode and per scenario (SDF3 and exact), the latencies, cards, costs, the PFH without a PST, the check verdict and the times |
| `results/conf/c4_risk.csv` | C4: per design and PST level where its late units change the PST written, the late units, the PFH per application and in total, the checker's PFH and verdict |
| `results/conf/c4_dropped.csv` | Dropped outputs: per C4 design the units on whose loss some post-fault scenario of an application has an output and another none (from SafeSADF's models and from the rule on the inputs), the scenarios without output, the reported latency of each such loss, the late units of `uav` at every PST level as C4 counts them and under the rule |
| `results/conf/c4_dropped_risk.csv` | Dropped outputs: per design and PST level where the rule changes the late units, those units, the PFH per application and in total (evaluator), the checker's PFH and verdict |
| `results/conf/c5_two_layer.csv` | C5: per design and setting SafeSADF's figure (evaluator and checker), the periods and latency |
| `results/conf/c5_prism.csv` | C5: per design, setting and accelerated point PRISM's probability of `unsafe` against the exact one |
| `results/conf/c5_dtmc.csv` | C5: per design, setting and step length the single model's F_unsafe(T), F_safe(T), PFH, error bound, states, the gaps between correct outputs it realises, its periods and SafeSADF's latency computed on its scenarios, the second method's figure, the build and solve times |
| `results/conf/ec2_exec.csv` | Execution check: per design, application, fault unit (or `none`, fault-free control), source model, time regime and seed, over 1,000 runs the checker's latency and nominal period, the simulator's due offset (over the analysis' scenario sequences, and over those the application's state machine admits) and mode periods, the cross-checks, the largest real gap and gap against the due schedule, the runs at and above the latency, the largest gap later in the post-fault mode and the decision slack |
| `results/conf/c6_scaling.csv` | C6: per model, pattern, layout and k the nodes, fault units, scenarios, SDF3 calls, analysis, risk and check times, and SDF3's largest relative distance from the exact figures |
| `results/journal/least_period.csv` | Least periods: per application the lower bound, the exact period of the best design found, whether they are equal, the evaluation that found it, its cores and cost |
| `results/journal/pilot.csv` | Pilot: per configuration the settings, evaluations, distinct designs, wall time per evaluation over the run and over the first and last quarter of its generations, feasible share, share of SDF3 in the work of the processes, analysis calls and cache hits, the size of the front, its least total cost and check verdict |
| `results/journal/pilot_cpsat.csv` | Pilot: per instance of SafeDSE's exact model the status, objective and wall time |
| `results/env.txt`, `results/journal/env.txt` | machine, Python and packages, SafeSADF, SafeDSE and SDF3 commits, MiniZinc and its solvers |

Every CSV ends with the provenance columns `tool_commit`, `tool_dirty`,
`sdf3_commit`, `seconds` (wall clock of the run) and `finished` (UTC).

## License

BSD 3-Clause, see [LICENSE](LICENSE). The submodules have their own licenses;
SDF3 (GNU GPL version 3) is built separately and is not part of this
repository, see [NOTICE](NOTICE).
