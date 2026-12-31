# Input parameters of the experiments

Where every number that enters an experiment comes from. A value without a
published source is marked **illustrative**; it serves to exercise the
method and is never presented as a measurement. Paths starting with
`SafeSADF/` or `SafeDSE/` are in the submodules, other paths in this
repository.

## S0: the duplex standby model (conference)

| Parameter | Value | Source |
|---|---|---|
| Actors and structure | source `Src`, primary `P`, backup `B`, detector `D`, sink `K`; all on one core, static order Src, P, B, D, K | duplex pattern with a standby spare (Armoush, *Design Patterns for Safety-Critical Embedded Systems*, PhD thesis, RWTH Aachen, 2010, Sec. 7.3); the record `duplex_standby` of `SafeSADF/data/patterns_modes.yaml` |
| Execution times | Src 1, P 10, B 10, D 2, K 1 | **illustrative**; the same as `SafeSADF/data/modes/WCETs.xml` |
| Takeover time of B | 25 (start-up, state restore and computation) | **illustrative**; `takeover_P` in `SafeSADF/data/modes/WCETs.xml` |
| Fault hypotheses | hot: no fault scenario; cold: single fault (one takeover, then the backup stays active); cold unrestricted: takeovers may repeat | the models of `exp_conf.py` |
| Timeline of the conference figure (`s0_trace.csv`) | the cold model's sequence: 3 nominal iterations, the iteration of the fault (nominal timing, its output lost), the takeover iteration, 3 post-fault iterations; process safety time 50 | figure choices, **illustrative**: the counts only set how much of the timeline is drawn; the PST is above the latency (43) so that the figure shows a takeover that succeeds, and no result depends on it |
| Tolerance of SDF3's figures | relative 1e-5 (six significant digits) | `SafeSADF/src/safesadf/evaluate/sdf3_backend.py` (`Sdf3Backend.rel_tol`) |

## Shared by C1, C2, C3 and C6: platform, problems and designs (conference)

Problems are written at run time by `problems.py` into `results/tmp/problems/`
(not tracked); the values below are those it writes.

| Parameter | Value | Source |
|---|---|---|
| Platform | an io card (slot 0) and channel cards, one core each, every card its own fault containment region (fault unit `fcr`) | **illustrative**; the structure of `SafeSADF/data/risk/platform.xml` |
| Core modes | `default` (cycle 1, 5 monetary units) and `slow` (cycle 2, 3 units, half the speed); card 10 units; memory 1000; SIL up to 4; no partitioning | **illustrative**; as `SafeSADF/data/risk/platform.xml` |
| Execution times, reference chain `Src -> P -> K` | `default`: Src 1, K 1, P (and every replica, spare and standby channel) 10, detector 2, standby 3, takeover 25, checker 3, voter 2, alternate 12, acceptance test 2, recovery 16, selector 1, fallback 4, fallback takeover 6, executive 2; `slow`: twice these | **illustrative**; `inputs/conf/library_WCETs.xml`: `default` equals `SafeSADF/data/library/WCETs.xml`, `slow` doubles it as `SafeSADF/data/risk/WCETs.xml` does |
| Graph of C1b | `Src -> P1 -> P2 -> K`, P1 and P2 of task types of their own with the times of P | **illustrative**; `inputs/conf/chain2.sdf.xml`, `inputs/conf/chain2_WCETs.xml` |
| SIL and fault model of the protected actor | SIL 2 and `random_hw` for the duplex standby, the doer/checker and the degraded fallback; SIL 3 and `random_hw` for triple modular redundancy and the dual 2-of-2; SIL 2 and `systematic_sw` for the recovery block | the SIL range and fault classes each record of `SafeSADF/data/patterns_modes.yaml` claims (the highest SIL of the records claiming 1 and 2, the lowest of those claiming 3 and 4), as `SafeSADF/tests/test_library.py` |
| Loss reaction | `fail_safe` for every actor | SafeSADF's default |
| Period bounds | 1000 for every mode (`period`, `degraded_period`, `fail_safe_period`) | **illustrative**, non-binding: the experiments measure periods and do not filter designs |
| Provisioning | every core at the highest SIL its nodes require, not partitioned | `designs.py`; the rule of SafeSADF's decoder (`safesadf.decode.provision`) |
| Cost model | profile `myklebust2015` of `SafeSADF/data/cost_model.xml` | Myklebust, Stalhane, Haugset, ISSC 2015 (via SafeSADF and SafeDSE) |
| Tolerance of SDF3's figures | relative 1e-5 for periods; for latencies relative 2e-5 plus twice the excess of the reference period (stated in the evaluation file) over the exact nominal period | `SafeSADF/docs/design.md` (Independent checker) |

## C1: pattern library on small graphs (conference)

| Parameter | Value | Source |
|---|---|---|
| C1a records | every record and variant of `SafeSADF/data/patterns_modes.yaml` (10) | SafeSADF's pattern library (`SafeSADF/docs/patterns.md`) |
| C1a layout | source and sink on the io card, every other node on a channel card of its own (5 channel cards) | the card layout of `SafeSADF/tests/test_library.py`, under which every placement relation holds |
| C1a expected mode periods | the "cards" column of `SafeSADF/docs/patterns.md` | worked out by hand there |
| C1b patterns | duplex standby (hot, warm, cold) and degraded fallback (hot, cold) on both actors, every pair of variants | the records with variants whose roles fit four cards |
| C1b bindings | every set partition of the active nodes into 2 to 4 cards that meets the placement relations (cards interchangeable), with every static order per card consistent with the data dependencies; 868 per pattern, one order each | enumeration, `conf_library.pair_bindings` |
| Not a design | a binding in which a cold spare fires in no health scenario (its takeover follows a loss that also stops the application) | SafeSADF's design file binds only nodes that fire in some scenario |
| Funnel of the bindings | per pattern, the bindings with the same variant on both actors: those on which the hot pair is a design, the cold pair is a design, both; for those where only the hot pair is a design, the sharing flags of the hot design (a spare on the card of the other actor's owner, else on a card with other work of the other actor, else no sharing) | method; no input value |

## C2: risk figure and its sensitivity (conference)

| Parameter | Value | Source |
|---|---|---|
| Designs | the C1a records in the layouts `own` (as C1a) and `io` (source, sink and every monitor on the io card, each channel on a card of its own); the C1b designs Pareto-optimal in (cards, nominal period, worst latency) per pair of variants; each with the cores of its spares in `default` and, where it has spares, in `slow` | the design set of C2 |
| Failure rate of every card | lambda_D in {5E-08, 2.5E-07, 5E-07, 2.5E-06, 5E-06, 2.5E-05} per hour | **illustrative**; the lambda_D column of IEC 61508-6:2010, Tables B.10 to B.13 |
| Coverage c | 0, 0.6, 0.9, 0.99 | **illustrative**; the DC column of the same tables |
| Common-cause factors | beta in {0.02, 0.10, 0.20}, beta_D = beta / 2 | **illustrative**; the same tables |
| Mission time, proof-test interval, restoration | 87,600 h (ten years), 8,760 h, 8 h | **illustrative**; as `SafeSADF/data/risk/safety.xml` (IEC 61508-6, Tables B.10 to B.13 for T1 and MTTR) |
| Process safety time | none; 10 (one below the smallest latency of the design set, 11); for each design each of its distinct exact latencies L (all whole numbers), written as L + 1 where the design's next latency is above L + 1, else as L (one level of one design: 22, next 23) | the sweep of C2. The PST is a whole number in SafeSADF's inputs. L + 1 keeps it off the boundary at which SafeSADF's evaluator decides lateness with SDF3's tolerance once; the set of late units, and so the figure, is that of PST = L, met, for every PST from L up to the next latency |
| Reference point | c = 0.9, beta = 0.02, beta_D = 0.01, lambda_D = 5E-06 | the values of `SafeSADF/data/risk` |
| Anchor | `SafeSADF/data/risk/chain.yaml`, cold duplex, spare in `default` or `slow`; expected PFH 5.37E-07 and 4.05E-06 | `SafeSADF/docs/design.md` (Risk figure) |
| Designs ranked | 34: the ten records and variants of C1a in each of two layouts with the default spare mode (20), and the seven of them that have a spare with the spare's core in mode `slow`, in both layouts (14) | C2's design set |
| Reversals without the lowest level | the same pairs, ties and grid as the reversals over every level, leaving out the level 10 that lies below every latency of the design set | method |
| Factors over the grid | per grid point (72) the largest ratio of the uncoupled PFH between the layouts of one record, variant and spare mode, and between the bindings of one pair of variants; the least and the largest over the grid | method; as the factors at the reference point |

## C3: check against IEC 61508-6 (conference)

| Parameter | Value | Source |
|---|---|---|
| Grid | lambda_D (six values), DC 0, 60, 90, 99 %, beta 2, 10, 20 % with beta_D = beta/2, T1 = 730, 2190, 4380, 8760 h; MTTR = MRT = 8 h: 288 points | IEC 61508-6:2010, Tables B.10 to B.13 (parameter columns; no cell of the tables is copied) |
| Closed forms | B.3.3.2.2 (1oo2), B.3.3.2.5 (2oo3), t_CE of B.3.3.2.1 | `iec61508.py`, from the standard |
| 1oo2 record | two identical channels and a masking voter | IEC 61508-6, Figure B.6; `inputs/conf/one_out_of_two.yaml` (the record of `SafeSADF/tests/test_risk.py`) |
| Layout | source, sink and voter on the io card (rate 0: IEC's group holds only the channels), each channel on a card of its own at lambda_D; P at SIL 3 | as `SafeSADF/tests/test_risk.py` |
| Mission time | T1 (one interval) and 10 T1 | the comparison of `SafeSADF/docs/design.md` (Risk figure) |
| Expected deviations | rare events (lambda_D T1 <= 0.01) at most 0.38 % (1oo2) and 0.96 % (2oo3); never above the closed form; 17.8 % and 29.0 % below at lambda_D = 2.5E-05, T1 = 8760 h | `SafeSADF/docs/design.md` (Risk figure) |
| Small points | lambda_D T1 <= 0.01 (180 of the 288 points of a record over one interval) | the bound of `SafeSADF/docs/design.md` (Risk figure) |
| Intervals drawn | the rows over one proof-test interval; the rows over ten stay in the data | a choice of the figure, not a result |

## C4: the UAV case study (conference)

| Parameter | Value | Source |
|---|---|---|
| Applications | `uav` (scenarios `lo` and `hi`: Avoid, Nav, Stab, Log, Shar) and `video` | Medina, Borde and Pautet, SIES 2016 (graph, times, period of 50 ms); `SafeSADF/data/case_study` (`uav.fsmsadf.xml`, `video.sdf.xml`) |
| Safety specification | SIL 3 for Avoid and Stab, loss reaction `drop` for Log and Shar, fault unit `fcr`; coverage 0.9, beta 0.02, beta_D 0.01, mission 87,600 h, T1 8,760 h, MTTR 8 h | `SafeSADF/data/case_study/safety.xml` (SILs and risk parameters **illustrative** there) |
| Platform | an io card (5E-07 per hour) and up to five channel cards (5E-06 per hour), one core each in mode `default`, prices of the case study's platform | **illustrative**; rates and prices as `SafeSADF/data/case_study/platform.xml`, five channel cards so that the dual 2-of-2 of both functions fits |
| Execution times | the case study's table, plus for the dual 2-of-2: selector 5 ms (Avoid, Stab in `lo` and `hi`); takeover 13 (Avoid), 25 (Stab, `lo`), 50 (Stab, `hi`) ms | case study: Medina et al., Sec. IV.A, via `SafeSADF/data/case_study/WCETs.xml`. Selector **illustrative**: the voter time of Medina et al.; takeover **illustrative**: 2.5 times the owner's time rounded up, the ratio of the library's takeover 25 to its computation 10 (`inputs/conf/case_study_dual_WCETs.xml`) |
| Patterns | Avoid and Stab: triple modular redundancy, dual 2-of-2 hot, dual 2-of-2 cold (the records admissible at SIL 3); Nav, Log, Shar, Video: none | `SafeSADF/data/patterns_modes.yaml` |
| Bindings | Nav, voters and selectors on the io card; the channels of Avoid and Stab on channel cards in every way the placement relations allow (cards interchangeable, at most five); Log with Shar, and Video, each on the io card or on any used channel card; one static order per card (the topological order of `lo`, ties Avoid's roles, Nav, Stab's roles, Log, Shar, Video, as the case study's design); TMR channels interchangeable. 4,728 bindings, 17,528 designs; the case study's design among them | enumeration, `conf_case.bindings` |
| Period bound of the analysis | 1000 ms, non-binding | **illustrative**: the experiment measures; Medina's 50 ms is applied in `make_macros.py` to the exact periods of every mode but the takeovers, for both applications |
| Process safety time of `uav` | none; 100, 75, 50 ms, each only where its set of late units differs from that of the next larger level; a level equal to an exact latency is written level + 1 unless that is a latency too | 100 ms (two periods) as `SafeSADF/data/case_study/desConst.xml`; 75 and 50 **illustrative** |
| Anchor | the case study's design on its own problem: 10 scenarios, period 45 ms in every mode, latencies 45, 90, 45 ms, cost 6284, PFH 1.028E-06 | `SafeSADF/docs/usage.md` and `SafeSADF/data/case_study/README.md` |
| Placement figures | the share of designs late per PST level among those with Log and Shar on the io card, overall and per protection of Stab; the placement of Log, Shar and Video in the published design, in the designs that dominate it and in the designs of its cost; the nodes of the io card in every design (card 0 of the binding) | method; the rule for late designs is the one above |
| Split by fault unit (`case_split`) | the published design and the safest design of its cost, each analysed once (the case study's own risk parameters, no PST) and in two readings: without PST (no late unit), and at PST 50 under the rule (the units whose exact latency exceeds 50 or whose loss leaves a scenario without output are late). The chain of each application (`uav`, `video`) is built with the late units given; the parts of its PFH by the state a dangerous failure leaves from and, out of `nominal`, by cause and unit (as the split of the unprotected chain) | method; the late units under the rule are those of `c4_dropped.csv` |
| Unit of a part | the fault unit whose failure is the first dangerous event (undetected failure, late takeover); a second failure out of `takeover_<unit>`, `post_<unit>` or `latent_<unit>` belongs to that unit and is marked `second`; a common-cause failure belongs to its group of units and is listed apart. Units are numbered as in the binding: 0 is the io card, then the cards in the order of the binding | choice of this repository; the sum over units and the common-cause part equals the application's PFH |
| Safest design of the cost | among the designs of the published design's cost (the least of the set) other than it, the least PFH at PST 50 under the rule | method |
| Loss that leaves a scenario without output (`c4_dropped`) | a loss after which some post-fault combined scenario of an application has an output firing and another has none (in C4: the card of Log and Shar, which leaves `lo` without output while `hi` keeps the output of Stab's pattern); SafeSADF reports the latency of the scenarios with output | SafeSADF's latency query (`evaluate/timing.py`, `latency_queries`); `SafeSADF/docs/design.md`, Applications with scenarios |
| Rule for such a loss | no latency bound: late at every process safety time (a detected loss leads to `unsafe`); the reported latency is kept as information. The other case-study figures (no PST, periods, costs) are unchanged | a choice of this repository: while the application stays in the scenario without output, no correct output follows the loss, so the longest interval without one (SafeSADF's definition of the takeover latency) is unbounded |
| Risk figure under the rule | for every design and PST level where the rule changes the late units of `uav`: the existing late units (exact latency above the level) and the dropped ones, given to the evaluator's risk chain and to the checker; the problem without PST; parameters as C4 | method; no single PST makes exactly these units late in every design |

## C5: two-layer risk figure against one stochastic model (conference)

| Parameter | Value | Source |
|---|---|---|
| Designs | the chain `Src -> P -> K` of `SafeSADF/data/risk`, P protected by the duplex standby in the io layout (Src, detector, K on the io card, P on card 1, the spare on card 2): cold with the spare's core in `default` (latency 43) or `slow` (78), hot (14) | `SafeSADF/data/risk` (values **illustrative** there) |
| Execution times | `default`: Src 1, P 10, D 2, K 1, spare 10, takeover 25; `slow` twice these | `SafeSADF/data/risk/WCETs.xml` (**illustrative**) |
| Rates and risk parameters | io card 5E-07, channel cards 5E-06 per hour; coverage 0.9, beta 0.02, beta_D 0.01; PST 50 | `SafeSADF/data/risk` (**illustrative**) |
| Settings | `iec`: mission 87,600 h, proof tests every 8,760 h, MTTR 8 h; `none`: the same without repair and proof tests | `SafeSADF/data/risk/safety.xml`; `none` removes two attributes |
| Step of the single model | near one nominal iteration (realistic: 14 time units at 1 ms each, tau = 3.89E-06 h, lambda tau = 1.94E-11, 2.25E10 steps) or near lambda_channel tau = 1E-10, 1E-08, 1E-06 and, for `iec`, 5E-06 (one hour, MTTR/8) or, for `none`, 1E-04, 1E-03, 1E-02 (accelerated); in each case the nearest tau that makes the proof-test interval (`iec`) or the mission (`none`) a whole number of steps | the time unit of the WCETs is **illustrative** (ms, as the case study); the grid of `conf_dtmc.py` |
| Proof tests | after every multiple of T1 (a whole number of steps) | `dtmc.py` |
| Arithmetic | 50 significant decimal digits, error bound recorded | `dtmc.py` |
| External solver | PRISM 4.8 at every accelerated point of at most 5E07 steps, agreement within 1E-06 relative | PRISM model checker (Kwiatkowska, Norman, Parker, CAV 2011) |

## C6: cost of the analysis (conference)

| Parameter | Value | Source |
|---|---|---|
| Chains | `Src -> A1 -> ... -> Ak -> K`, k = 1, 2, 4, 8, 16, 32, every Ai of task type P (times of `inputs/conf/library_WCETs.xml`) | **illustrative**; written by `conf_scaling.py` |
| Patterns | cold duplex standby (SIL 2) or triple modular redundancy (SIL 3) on every Ai | SafeSADF's library |
| Layouts | `own`: source, sink, detectors and voters on the io card, every channel on a card of its own; `shared`: owners on card 1, spares or second replicas on card 2, third replicas on card 3 | **illustrative** |
| Rates and risk parameters | every card 5E-06 per hour; c = 0.9, beta = 0.02, beta_D = 0.01, mission 87,600 h, T1 8,760 h, MTTR 8 h | **illustrative**; `SafeSADF/data/risk` |
| Case study | the reference design of `SafeSADF/data/case_study` | Medina, Borde and Pautet, SIES 2016 (graph, times, period); platform and safety values illustrative (`SafeSADF/data/case_study/README.md`) |
| mp3decoder | SDF3's `mp3decoder.xml` (SDF3 7486f5b, five scenarios, 30 actors), derived at run time into `build/` by `derive_sdf3.py`: a type per actor and scenario, the WCET table from the file's `arm7` times | execution times **as shipped with SDF3** (their publication is not traced) |
| mp3decoder protection | `PolySynthRight`, the actor with the largest execution time without a self-loop, by the cold duplex standby; detector, standby and takeover times at 2, 3 and 25 tenths of its time; its copies on card 1, the spare's on card 2, all else on the io card | **illustrative**; ratios of the library's times |

## Further checks of the conference results (conference)

| Parameter | Value | Source |
|---|---|---|
| Unprotected chain | the chain of C2 with P left unprotected (`none`); P claims SIL 1, what `none` provides; platform, failure rates, risk parameters and reference point as C2; both layouts (they coincide: P sits on a card of its own) | **illustrative**; as C2 |
| Split of the PFH | per source state of the chain; out of `nominal` split by cause (undetected failure of a unit that drives the output, detected loss with a late takeover, common cause) from SafeSADF's public risk functions; the causes must add up to the chain's rate and the parts to the checker's PFH (relative 1e-9) | method; no input value |
| Ties of the ranking | two PFH values are tied when they differ by at most 1E-09 relative | the checker's relative tolerance on the risk figure |
| Kendall's tau | tau-b | the variant of `scipy.stats.kendalltau` |
| Tests counted | `SafeSADF/tests/test_check.py`, `test_check_modes.py`, `test_check_risk.py` at the pinned commit. Mutation test: a function named `test_a_*_fails_*`, `test_an_*_fails_*` or `test_mutation_is_rejected_by_its_record`; hand-value test: a function that asserts a figure of the checker (`.figures[...]`) equal to a literal worked out in the test. The list is `generated/conf/data/checker_tests.csv` | the test files |
| Peak memory | `/usr/bin/time -v` around one C6 row in a process of its own, with the largest chain (TMR, layout `own`, k = 32), `mp3decoder` and the case study; the largest resident size of the process (`rss_self`), of its largest child (SDF3 or the checker, `rss_children`) and of the tree (`rss_tree`) | method |
| Workers of the case-study run | the CPU count minus one (7 on the recorded machine) | `conf_case.py` |
| Random WCET tables | every task type of `inputs/conf/chain2_WCETs.xml` (one draw each, in file order) has its time of mode `default` multiplied by a factor uniform in [0.5, 1.5] and rounded to a whole number of at least 1; mode `slow` keeps twice that time; seeds 3001 to 3008 (`random.Random(seed)`) | **illustrative**; the spread is a choice of this experiment |
| Bindings of the sweep | C1b's: every binding of the chain of two protected actors onto 2 to 4 cards that meets the placement relations, the same variant (hot or cold) on both actors, for the duplex standby and the degraded fallback | C1b |

## Execution check of the takeover latency (conference)

| Parameter | Value | Source |
|---|---|---|
| Designs | C5's three designs of `SafeSADF/data/risk` (cold with the spare's core in `default` or `slow`, hot); C1a's ten designs of the library on the card layout; the case study's own design (`SafeSADF/data/case_study/uav.design.json`); each analysed with SDF3 and checked | as C1a, C5 and C6 |
| Units | every fault unit (card) on whose loss an application has a takeover latency; plus a fault-free control per application | the evaluation files |
| Source models | `self_timed`: a firing starts when its core and its inputs are ready, initial tokens at time 0 (the model of the analysis); `time_triggered`: in addition, a node of an actor without input channel starts iteration k no earlier than k times the exact nominal period | method; the second is **illustrative** of a sampled plant |
| Time regimes | `wcet`; `uniform`: W k / 1000, k uniform in [1000 f, 1000], f = 1/2 and 1/10; `two_point`: f W or W with probability 1/2 each, f = 1/10; `fast_then_slow`: f W for firings that start before the fault instant, W after, f = 1/10 | **illustrative**; W from the evaluation file |
| Fault instant | uniform on a grid of 10^6 points over 20 nominal periods from the completion of the iteration of the first output | **illustrative** |
| Fault | fail-silent loss of the card; a firing on it that would end after the fault instant delivers nothing, and its consumers learn it by timeout at its WCET; the next iteration runs the takeover (if any), then the post-fault scenario; a card that holds no node of nominal operation is lost in the iteration running at the fault instant | SafeSADF's latency semantics (`docs/design.md`, Takeover latency) |
| Application scenarios | the case study's `lo` and `hi`: a random walk, uniform over the transitions of each state | **illustrative** |
| Horizon | 5 iterations after the first output of a post-fault iteration; at most 300 iterations after the loss | method |
| Due schedule | output k due at k mu + lat_nom: mu the checker's exact nominal period (the latency record's reference), lat_nom the largest lateness of a nominal execution at the WCETs with the same source model (60 iterations; for the case study every 8-iteration prefix of `lo`/`hi` followed by a constant tail, any scenario first, as the analysis' nominal^ω; the largest over the sequences that start in `lo`, the initial state, is kept as `lat_nom_fsm`) | method; SafeSADF's latency frame (`docs/design.md`, Takeover latency) |
| Mode periods measured | at the WCETs, the largest advance of a node per iteration between iterations 200 and 400 (case study: constant and alternating `lo`/`hi`) | method |
| Runs and seeds | 1,000 runs per row; seeds 3001 to 3420 in task order, run r of seed s from `random.Random(s * 1000003 + r)` | **illustrative** |
| Largest ratios | the largest real gap divided by the latency, over the rows of one source model, without the loss whose sink is dropped (for the case study) and with it; the row that gives it (application, unit, regime) is named | method |
| Excess of fixed-instant sources | at the WCETs, the due gap of the pairs above the latency, divided by the latency | method |
| Firings before the loss is known | the pairs with a negative decision slack in some row: the largest due and real gap of those rows against the latency. The rows hold maxima over all runs of the row, not of the runs with a negative slack, so the figure is an upper bound for the affected runs (exact where every run of a row has a negative slack, as at the WCETs) | method |
| Designs not of the library | the three designs of `SafeSADF/data/risk`: cold duplex with the spare's core in `default`, cold duplex with it in `slow`, hot duplex | C5's designs |

## RASTA, Sobel, JPEG and the case study with the pattern library (journal)

Written by `journal_inputs.py` into `inputs/journal/` and used through
`journal_problems.py`.

| Parameter | Value | Source |
|---|---|---|
| Graphs and nominal times | RASTA (`c_rasta`, 7 actors), Sobel (`a_sobel`, 4 actors), JPEG encoder with three parallel branches (`jpeg_r3`, 6 actors, repetition vector 1 1 3 3 1 1) | benchmark of Rosvall and Sander (ACM TODAES, 2017) via SafeDSE; `SafeSADF/data/rosvall/a_sobel.hsdf.xml`, `SafeSADF/data/apps/` |
| Platform | `mixed_3type`: up to 3 cards with 2 cortexR cores (SIL 4), 3 with 2 ppcE200 (SIL 4), 4 with 4 cortexM (SIL 2) | **illustrative**; SafeDSE, `SafeSADF/data/platform/mixed_3type.xml` |
| Times of the actors | nominal time x cycle factor of the core mode, rounded to the nearest whole number | **illustrative**; the rule of `SafeDSE/tools/mkwcets.py`. RASTA's rows equal `SafeSADF/data/WCETs_3type.xml` |
| Times of the pattern components | factor x nominal time of the actor, rounded up, x cycle factor, rounded up. Factors: detector 0.2, standby 0.3, takeover 2.5, checker 0.3, voter 0.2, alternate 1.2, acceptance test 0.2, recovery 1.6, selector 0.1, fallback 0.4, fallback takeover 0.6, executive 0.2 | **illustrative**; `COMPONENT_FACTORS` of `SafeSADF/tools/generate_graph.py`, the ratios of the library's reference chain (`SafeSADF/data/library/WCETs.xml`) |
| SILs (default 1) | RASTA: frontEnd 3, compJah 3, backEnd 2. Sobel: get_pixel 3, abs 2. JPEG: getImage 3, Huffman 2 | **illustrative**. RASTA: `SafeDSE/data/safety_rasta.xml`. Sobel: `safety_sobel3.xml` there; abs is added, so that an actor of SIL 2 has the hot, warm and cold duplex. JPEG: `safety_jpeg.xml` there, which names the first copies of the single-rate graph; here the SIL holds for every firing |
| Fault model, fault unit | `random_hw`, card (`fcr`) | the library's standby patterns cover random hardware faults only |
| Loss reaction | `drop` for every actor; `recover` where recovery bindings are compared | **illustrative**. As SafeSADF's generated graphs. With `fail_safe` the loss of a card that holds any unprotected actor stops the application, and a design could meet a process safety time by stopping |
| Migration delay | restart = 1.5 x the mean nominal time of the actors, rounded up (RASTA 217, Sobel 224, JPEG 1191, case study 15), plus 1 per unit of state | **illustrative**: what a cold takeover adds to the computation (factor 2.5) on average, so that a migration and a cold takeover cost about the same. Case study: the mean over the actors of the larger of the times in `lo` and `hi`; its graphs state no state sizes |
| Period bounds | 1.0, 1.25 and 1.5 x the least period, rounded up: RASTA 235, 294, 353; Sobel 320, 400, 480; JPEG 2524, 3155, 3786. Every mode has the same bound | **illustrative** factors. The least period is the largest nominal time of an actor: no core is faster than cycle factor 1, so no design goes below it. A design with every replica firing that reaches it: `results/journal/least_period.csv` |
| Process safety times | 1, 1.5, 2 and 3 period bounds, rounded up, plus 1 | **illustrative**. A hot takeover takes exactly one period, and SafeSADF's evaluator counts a latency equal to the process safety time as late (tolerance of SDF3's figures); the 1 avoids that |
| Case study | the C4 problem: five channel cards and times for the dual 2-of-2; period bound 50 ms for both applications | as C4. The case study that comes with SafeSADF admits triple modular redundancy only, so it has no hot or cold variant to choose from |

Patterns and variants that SafeSADF's decoder offers each actor
(`journal_inputs.py --table`). The library has no warm variant for SIL 3.

| Application | Actor | SIL | Admissible patterns (variants) |
|---|---|---|---|
| rasta | frontEnd | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| rasta | rasta | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| rasta | powspec | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| rasta | audspec | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| rasta | compJah | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| rasta | rastaFilter | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| rasta | backEnd | 2 | duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| sobel | get_pixel | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| sobel | gx | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| sobel | gy | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| sobel | abs | 2 | duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| jpeg | getImage | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| jpeg | CC | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| jpeg | DCT | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| jpeg | Huffman | 2 | duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| jpeg | CS | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| jpeg | writeImage | 1 | none, duplex_standby (hot, warm, cold), doer_checker_failsafe, degraded_fallback (hot, cold) |
| case_study | Avoid | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| case_study | Nav | 1 | none |
| case_study | Stab | 3 | tmr_two_of_three, dual_two_of_two_standby (hot, cold) |
| case_study | Log | 0 | none |
| case_study | Shar | 0 | none |
| case_study | Video | 0 | none |

## Pilot of the journal experiments

| Parameter | Value | Source |
|---|---|---|
| Seed, processes | 901; 8 | method; the seed is used by no experiment and by none of SafeSADF's tuning runs |
| Evaluations | 8 to 5,000 per configuration (column `settings`), population 50 or the whole budget where that is smaller; 200 random genomes for `sample` | method: sized for runs of a minute, longer where the trend of the cost or the first feasible design was asked |
| Period bound, process safety time | 1.25 x the least period and two periods of it, unless the name says otherwise; `nopst`: no process safety time; `sample`: no period bound and a process safety time that binds nothing | the values of `inputs/journal/bounds.yaml` |
| Generated graphs | seed 1, SafeSADF's default parameters | **illustrative**; `SafeSADF/tools/generate_graph.py` |
| SDF3 models | `mp3decoder`, `fsmsadf-susan`: an io card and five channel cards; the largest actor without a self-loop at SIL 2 with the duplex standby, every other actor unprotected | times **as shipped with SDF3**; the rest **illustrative**, as C6 |
| Exact model | SafeDSE's MiniZinc model, CP-SAT with 4 threads, limits 60 and 120 s | method |
