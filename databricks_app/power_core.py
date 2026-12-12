"""Power and sample-size engine for A/B test planning, built on statsmodels.

Every power number comes from statsmodels:
  - proportions: power_proportions_2indep (two-proportion z-test), NormalIndPower +
    proportion_effectsize (Cohen's h), NormalIndPower(ratio=0) for one sample vs. a benchmark
  - means: TTestIndPower, NormalIndPower (two independent samples), TTestPower (paired / one-sample)
  - more than two groups: FTestAnovaPower (means), GofChisquarePower (proportions, 2 x k table)

Solving works the same way for every test: power is monotone in sample size and in effect size,
so required n and minimum detectable effect (MDE) are found by root-finding on the statsmodels
power function. This keeps one-sided tests, unequal allocation, non-inferiority margins and
CUPED handled the same way in every design.

Conventions
  diff    = treatment − control, in metric units (proportions as fractions, e.g. 0.01 = 1 pp)
  ratio   = n_treatment / n_control
  alternative: 'two-sided', 'larger' (treatment > control), 'smaller' (treatment < control)
  margin  = non-inferiority margin (> 0). H0: diff ≤ −margin vs H1: diff > −margin ('larger').
  var_factor = 1 − ρ² for CUPED: a test with n users behaves like one with n / var_factor.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from statistics import NormalDist

import numpy as np
from scipy.optimize import brentq
from statsmodels.stats.power import (
    FTestAnovaPower,
    GofChisquarePower,
    NormalIndPower,
    TTestIndPower,
    TTestPower,
    normal_power_het,
)
from statsmodels.stats.proportion import power_proportions_2indep, proportion_effectsize

ALTERNATIVES = ("two-sided", "larger", "smaller")

# method keys
WALD = "wald"          # two proportions, z-test (statsmodels power_proportions_2indep)
COHEN_H = "cohen_h"    # two proportions, arcsine / Cohen's h
ONE_PROP = "one_prop"  # one proportion vs. benchmark
T_IND = "t_ind"        # two means, t-test
Z_IND = "z_ind"        # two means, z-test
T_PAIRED = "t_paired"  # paired or one-sample mean, t-test

PROPORTION_METHODS = (WALD, COHEN_H, ONE_PROP)
ONE_GROUP_METHODS = (ONE_PROP, T_PAIRED)
MAX_N = 1e10


@dataclass(frozen=True)
class Design:
    method: str
    baseline: float               # control proportion / mean (benchmark for one-sample)
    sd: float | None = None       # SD for means (SD of differences for paired)
    alpha: float = 0.05           # per-comparison alpha (already multiplicity-adjusted)
    alternative: str = "two-sided"
    ratio: float = 1.0            # n_treatment / n_control (ignored for one-group designs)
    margin: float = 0.0           # non-inferiority margin, > 0 means NI test
    var_factor: float = 1.0       # CUPED variance factor 1 − ρ²

    def __post_init__(self):
        if self.alternative not in ALTERNATIVES:
            raise ValueError(f"alternative must be one of {ALTERNATIVES}")
        if not 0 < self.alpha < 1:
            raise ValueError("alpha must be in (0, 1)")
        if self.ratio <= 0:
            raise ValueError("ratio must be > 0")
        if not 0 < self.var_factor <= 1:
            raise ValueError("var_factor must be in (0, 1]")
        if self.margin < 0:
            raise ValueError("margin must be ≥ 0")
        if self.margin > 0 and self.alternative != "larger":
            raise ValueError("non-inferiority tests are one-sided ('larger')")
        if self.margin > 0 and self.method in (COHEN_H, ONE_PROP):
            raise ValueError("non-inferiority is supported for the z-test of proportions and for means")
        if self.method in PROPORTION_METHODS and not 0 < self.baseline < 1:
            raise ValueError("baseline proportion must be in (0, 1)")
        if self.method not in PROPORTION_METHODS and (self.sd is None or self.sd <= 0):
            raise ValueError("a positive SD is required for means")

    @property
    def one_group(self) -> bool:
        return self.method in ONE_GROUP_METHODS


# ----------------------------------------------------------------- power ----
def power(d: Design, n_control: float, diff: float, n_treatment: float | None = None) -> float:
    """Power of the test for given group sizes and true difference.

    For one-group designs n_control is the number of users (or pairs) and n_treatment is ignored.
    """
    if n_treatment is None:
        n_treatment = n_control * d.ratio
    nc = n_control / d.var_factor
    nt = n_treatment / d.var_factor

    if d.method in PROPORTION_METHODS:
        pt = d.baseline + diff
        if not 0 < pt < 1:
            return float("nan")

    if d.method == WALD:
        # statsmodels group 1 = treatment, nobs2 = ratio * nobs1 = control
        r_sm = nc / nt
        if d.margin == 0:
            return float(power_proportions_2indep(diff, d.baseline, nt, ratio=r_sm, alpha=d.alpha,
                                                  alternative=d.alternative, return_results=False))
        # Non-inferiority (statsmodels only supports value=0): Wald test with unpooled variance
        std = math.sqrt(pt * (1 - pt) + d.baseline * (1 - d.baseline) / r_sm)
        return float(normal_power_het(diff + d.margin, nt, d.alpha, std_null=std,
                                      std_alternative=std, alternative="larger"))
    if d.method == COHEN_H:
        h = proportion_effectsize(pt, d.baseline)
        return float(NormalIndPower().power(h, nt, d.alpha, ratio=nc / nt, alternative=d.alternative))
    if d.method == ONE_PROP:
        h = proportion_effectsize(pt, d.baseline)
        return float(NormalIndPower().power(h, nc, d.alpha, ratio=0, alternative=d.alternative))

    es = (diff + d.margin) / d.sd
    if d.method == Z_IND:
        return float(NormalIndPower().power(es, nt, d.alpha, ratio=nc / nt, alternative=d.alternative))
    if d.method == T_IND:
        p = TTestIndPower().power(es, nt, d.alpha, ratio=nc / nt, alternative=d.alternative)
        # statsmodels' noncentral-t can return NaN at very large df; the t is normal there
        if not np.isfinite(p):
            p = NormalIndPower().power(es, nt, d.alpha, ratio=nc / nt, alternative=d.alternative)
        return float(p)
    if d.method == T_PAIRED:
        p = TTestPower().power(es, nc, d.alpha, alternative=d.alternative)
        if not np.isfinite(p):
            p = NormalIndPower().power(es, nc, d.alpha, ratio=0, alternative=d.alternative)
        return float(p)
    raise ValueError(f"unknown method {d.method}")


# ------------------------------------------------------------- solve for n ----
@dataclass(frozen=True)
class SampleSize:
    n_control: int          # users (or pairs) for one-group designs
    n_treatment: int        # 0 for one-group designs
    achieved_power: float

    @property
    def total(self) -> int:
        return self.n_control + self.n_treatment


def solve_n(d: Design, diff: float, target_power: float) -> SampleSize | None:
    """Smallest integer group sizes reaching target_power; None if unreachable
    (e.g. the effect points against a one-sided alternative)."""
    n_min = 2.0 if d.method in (T_IND, T_PAIRED) else 1.0

    def gap(n):
        return power(d, n, diff) - target_power

    if not math.isfinite(gap(n_min)):
        return None
    if gap(n_min) >= 0:
        n = n_min
    else:
        # bracket by doubling, so the solver never evaluates absurdly large n
        lo, hi = n_min, n_min * 2
        while gap(hi) < 0:
            lo, hi = hi, hi * 2
            if hi > MAX_N:
                return None
        n = brentq(gap, lo, hi, xtol=1e-6, rtol=1e-12, maxiter=500)

    n_c = math.ceil(n - 1e-9)
    if d.one_group:
        return SampleSize(n_c, 0, power(d, n_c, diff))
    def n_t_for(c):
        return math.ceil(c * d.ratio - 1e-9)

    # integer rounding can leave power a hair short (step up) or, with rounded-up treatment
    # groups, a little to spare (step down) — end at the smallest integer design that works
    while power(d, n_c, diff, n_t_for(n_c)) < target_power - 1e-12:
        n_c += 1
    while n_c > n_min and power(d, n_c - 1, diff, n_t_for(n_c - 1)) >= target_power - 1e-12:
        n_c -= 1
    n_t = n_t_for(n_c)
    return SampleSize(n_c, n_t, power(d, n_c, diff, n_t))


# ----------------------------------------------------------- solve for MDE ----
def _direction(d: Design, direction: int) -> int:
    if d.alternative == "larger":
        return 1
    if d.alternative == "smaller":
        return -1
    return 1 if direction >= 0 else -1


def solve_mde(d: Design, n_control: float, target_power: float, direction: int = 1,
              n_treatment: float | None = None) -> float | None:
    """Smallest |true difference| (treatment − control) with the target power.

    For two-sided tests `direction` picks an increase (+1) or decrease (−1).
    For non-inferiority the result is the true difference needed, which can be negative
    (anything above −margin can be shown non-inferior with enough data).
    Returns None if no effect inside the valid range reaches the target power.
    """
    sign = _direction(d, direction)
    base = -d.margin

    if d.method in PROPORTION_METHODS:
        upper = (1 - 1e-9 - d.baseline - base) if sign > 0 else (d.baseline - 1e-9 + base)
    else:
        upper = 50 * d.sd

    def gap(x):
        return power(d, n_control, base + sign * x, n_treatment) - target_power

    lo = 1e-12
    if upper <= lo or gap(upper) < 0:
        return None
    x = brentq(gap, lo, upper, xtol=1e-12, maxiter=500)
    return base + sign * x


def power_given_n(d: Design, n_control: float, diff: float, n_treatment: float | None = None) -> float:
    return power(d, n_control, diff, n_treatment)


# -------------------------------------------------- closed-form cross-check ----
def normal_approx_n_control(d: Design, diff: float, target_power: float) -> float:
    """Textbook normal approximation (unpooled variances) for a cross-check of the solver."""
    sides = 2 if d.alternative == "two-sided" else 1
    z_a = NormalDist().inv_cdf(1 - d.alpha / sides)
    z_b = NormalDist().inv_cdf(target_power)
    eff = diff + d.margin
    if d.method == ONE_PROP:
        pt = d.baseline + diff
        num = z_a * math.sqrt(d.baseline * (1 - d.baseline)) + z_b * math.sqrt(pt * (1 - pt))
        return num ** 2 / eff ** 2 * d.var_factor
    if d.method == T_PAIRED:
        return (z_a + z_b) ** 2 * d.sd ** 2 / eff ** 2 * d.var_factor
    if d.method in PROPORTION_METHODS:
        pt = d.baseline + diff
        v_c, v_t = d.baseline * (1 - d.baseline), pt * (1 - pt)
    else:
        v_c = v_t = d.sd ** 2
    return (z_a + z_b) ** 2 * (v_c + v_t / d.ratio) / eff ** 2 * d.var_factor


# ------------------------------------------------------- more than 2 groups ----
def cohens_f(means: list[float], sd: float) -> float:
    """Cohen's f for equal-sized groups."""
    m = np.asarray(means, dtype=float)
    return float(np.sqrt(np.mean((m - m.mean()) ** 2)) / sd)


def cohens_w_rates(rates: list[float]) -> float:
    """Cohen's w for a 2 x k table of conversion rates with equal group sizes."""
    p = np.asarray(rates, dtype=float)
    k = len(p)
    pbar = p.mean()
    p1 = np.concatenate([p, 1 - p]) / k
    p0 = np.concatenate([np.full(k, pbar), np.full(k, 1 - pbar)]) / k
    return float(np.sqrt(np.sum((p1 - p0) ** 2 / p0)))


def anova_solve(k: int, alpha: float, f: float | None = None, n_total: float | None = None,
                power: float | None = None) -> float:
    """FTestAnovaPower.solve_power — leave exactly one of f, n_total, power as None."""
    return float(FTestAnovaPower().solve_power(effect_size=f, nobs=n_total, alpha=alpha,
                                               power=power, k_groups=k))


def chisq_solve(k: int, alpha: float, w: float | None = None, n_total: float | None = None,
                power: float | None = None) -> float:
    """GofChisquarePower.solve_power for a 2 x k table (df = k − 1)."""
    return float(GofChisquarePower().solve_power(effect_size=w, nobs=n_total, alpha=alpha,
                                                 power=power, n_bins=k))


# --------------------------------------------------------------- planning ----
def days_needed(total_users: int, daily_users: float, exposure: float = 1.0) -> int:
    return math.ceil(total_users / (daily_users * exposure))


def with_alpha(d: Design, alpha: float) -> Design:
    return replace(d, alpha=alpha)
