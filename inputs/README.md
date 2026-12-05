# Inputs

Input files made for the experiments (problems, platforms, graphs), in the
formats of SafeSADF (`SafeSADF/docs/inputs.md`). Each file states its source
in a comment, or that its values are illustrative; `PARAMETERS.md` collects
them. Inputs of SafeSADF and SafeDSE are used from the submodules and not
copied here.

## `conf/`

| File | Content |
|---|---|
| `library_WCETs.xml` | execution times of SafeSADF's reference chain for every key of its pattern library, core modes `default` and `slow` |
| `chain2.sdf.xml`, `chain2_WCETs.xml` | the chain `Src -> P1 -> P2 -> K` of C1b and its execution times |
| `one_out_of_two.yaml` | the 1oo2 pattern record of C3 (IEC 61508-6, Figure B.6) |
| `case_study_dual_WCETs.xml` | the selector and takeover times that the dual 2-of-2 needs on the UAV case study (C4), merged with the case study's table at run time |

Platforms, safety specifications and design constraints are written at run
time by `problems.py` (values in `PARAMETERS.md`).
