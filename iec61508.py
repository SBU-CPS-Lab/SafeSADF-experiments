"""Closed forms of IEC 61508-6:2010, Annex B, for the comparison of C3.

Average frequency of a dangerous failure per hour (PFH) of a group of
identical channels in the high-demand or continuous mode, with the
beta-factor model of common-cause failures (Annex D):

- 1oo2 (B.3.3.2.2):
  PFH = 2 ((1 - beta_D) lambda_DD + (1 - beta) lambda_DU) (1 - beta) lambda_DU t_CE
        + beta lambda_DU
- 2oo3 (B.3.3.2.5):
  PFH = 6 ((1 - beta_D) lambda_DD + (1 - beta) lambda_DU) (1 - beta) lambda_DU t_CE
        + beta lambda_DU

with the channel equivalent mean down time (B.3.3.2.1)

  t_CE = lambda_DU / lambda_D (T1 / 2 + MRT) + lambda_DD / lambda_D MTTR,

lambda_DU = (1 - DC) lambda_D and lambda_DD = DC lambda_D. The forms are
first-order approximations for rare events (B.3.1: valid for PFH below
1E-05). Written here from the standard, independently of SafeSADF.
"""
from __future__ import annotations

# The parameter grid of Tables B.10 to B.13 (IEC 61508-6:2010): failure rate
# per hour, diagnostic coverage, common-cause factor (beta_D = beta / 2) and
# proof-test interval in hours; mean time to restoration and mean repair
# time 8 h.
LAMBDA_D = (0.5e-7, 2.5e-7, 0.5e-6, 2.5e-6, 0.5e-5, 2.5e-5)
DC = (0.0, 0.6, 0.9, 0.99)
BETA = (0.02, 0.10, 0.20)
T1 = (730.0, 2190.0, 4380.0, 8760.0)
MTTR = 8.0
MRT = 8.0

#: channel pairs whose double failure is dangerous
PAIRS = {"1oo2": 2, "2oo3": 6}


def t_ce(lambda_d: float, dc: float, t1: float, mttr: float = MTTR, mrt: float = MRT) -> float:
    """Channel equivalent mean down time (B.3.3.2.1)."""
    du, dd = (1 - dc) * lambda_d, dc * lambda_d
    return du / lambda_d * (t1 / 2 + mrt) + dd / lambda_d * mttr


def pfh(arch: str, lambda_d: float, dc: float, beta: float, t1: float,
        beta_d: float | None = None, mttr: float = MTTR, mrt: float = MRT) -> float:
    """PFH of a 1oo2 (B.3.3.2.2) or 2oo3 (B.3.3.2.5) group."""
    if beta_d is None:
        beta_d = beta / 2
    du, dd = (1 - dc) * lambda_d, dc * lambda_d
    independent = PAIRS[arch] * ((1 - beta_d) * dd + (1 - beta) * du) * (1 - beta) * du \
        * t_ce(lambda_d, dc, t1, mttr, mrt)
    return independent + beta * du


def grid() -> list[tuple[float, float, float, float]]:
    """The 288 points (lambda_D, DC, beta, T1) of Tables B.10 to B.13."""
    return [(lam, dc, beta, t1) for t1 in T1 for lam in LAMBDA_D for dc in DC for beta in BETA]
