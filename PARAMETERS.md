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
