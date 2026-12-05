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
| Tolerance of SDF3's figures | relative 1e-5 for periods, 2e-5 for latencies | `SafeSADF/docs/design.md` (Independent checker) |

## C1: pattern library on small graphs (conference)

| Parameter | Value | Source |
|---|---|---|
| C1a records | every record and variant of `SafeSADF/data/patterns_modes.yaml` (10) | SafeSADF's pattern library (`SafeSADF/docs/patterns.md`) |
| C1a layout | source and sink on the io card, every other node on a channel card of its own (5 channel cards) | the card layout of `SafeSADF/tests/test_library.py`, under which every placement relation holds |
| C1a expected mode periods | the "cards" column of `SafeSADF/docs/patterns.md` | worked out by hand there |
| C1b patterns | duplex standby (hot, warm, cold) and degraded fallback (hot, cold) on both actors, every pair of variants | the records with variants whose roles fit four cards |
| C1b bindings | every set partition of the active nodes into 2 to 4 cards that meets the placement relations (cards interchangeable), with every static order per card consistent with the data dependencies; 868 per pattern, one order each | enumeration, `conf_library.pair_bindings` |
| Not a design | a binding in which a cold spare fires in no health scenario (its takeover follows a loss that also stops the application) | SafeSADF's design file binds only nodes that fire in some scenario |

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

## C3: check against IEC 61508-6 (conference)

| Parameter | Value | Source |
|---|---|---|
| Grid | lambda_D (six values), DC 0, 60, 90, 99 %, beta 2, 10, 20 % with beta_D = beta/2, T1 = 730, 2190, 4380, 8760 h; MTTR = MRT = 8 h: 288 points | IEC 61508-6:2010, Tables B.10 to B.13 (parameter columns; no cell of the tables is copied) |
| Closed forms | B.3.3.2.2 (1oo2), B.3.3.2.5 (2oo3), t_CE of B.3.3.2.1 | `iec61508.py`, from the standard |
| 1oo2 record | two identical channels and a masking voter | IEC 61508-6, Figure B.6; `inputs/conf/one_out_of_two.yaml` (the record of `SafeSADF/tests/test_risk.py`) |
| Layout | source, sink and voter on the io card (rate 0: IEC's group holds only the channels), each channel on a card of its own at lambda_D; P at SIL 3 | as `SafeSADF/tests/test_risk.py` |
| Mission time | T1 (one interval) and 10 T1 | the comparison of `SafeSADF/docs/design.md` (Risk figure) |
| Expected deviations | rare events (lambda_D T1 <= 0.01) at most 0.38 % (1oo2) and 0.96 % (2oo3); never above the closed form; 17.8 % and 29.0 % below at lambda_D = 2.5E-05, T1 = 8760 h | `SafeSADF/docs/design.md` (Risk figure) |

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
