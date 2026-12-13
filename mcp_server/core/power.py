"""Experiment-design math for the MCP server, on top of the calculator's power engine.

Every number comes from `power_core.py`, the same statsmodels engine behind the
Experiment Power Studio app (databricks_app/), so Claude and the calculator always
agree. `power_core.py` here is a copy of databricks_app/power_core.py; the test
`test_power_core_matches_calculator` fails if the two drift apart.

Mapping to power_core:
  binary metrics      -> WALD   (two-proportion z-test, power_proportions_2indep)
  continuous metrics  -> Z_IND  (two-sample z-test, NormalIndPower)
  several treatments  -> alpha / (number of treatment arms)   (Bonferroni)
  CUPED               -> var_factor = 1 - rho^2
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import power_core as pc


@dataclass
class Design:
    alpha: float = 0.05              # family-wise, across treatment arms
    power: float = 0.80
    n_variants: int = 2              # including control
    two_sided: bool = True
    treatment_ratio: float = 1.0     # n_treatment / n_control for each arm
    cuped_rho: float = 0.0           # pre/post correlation; variance x (1 - rho^2)

    def validate(self) -> None:
        if not 0 < self.alpha < 0.5:
            raise ValueError("alpha must be between 0 and 0.5")
        if not 0.5 <= self.power < 1:
            raise ValueError("power must be between 0.5 and 1")
        if not 2 <= self.n_variants <= 10:
            raise ValueError("n_variants must be between 2 and 10 (including control)")
        if not 0.1 <= self.treatment_ratio <= 10:
            raise ValueError("treatment_ratio must be between 0.1 and 10")
        if not 0 <= abs(self.cuped_rho) < 1:
            raise ValueError("cuped_rho must be in (-1, 1)")

    @property
    def alpha_per_comparison(self) -> float:
        return self.alpha / (self.n_variants - 1)

    @property
    def variance_factor(self) -> float:
        return 1 - self.cuped_rho**2

    def engine(self, method: str, baseline: float, sd: float | None, mde_sign: float = 1.0) -> pc.Design:
        if self.two_sided:
            alternative = "two-sided"
        else:
            alternative = "larger" if mde_sign >= 0 else "smaller"
        return pc.Design(method=method, baseline=baseline, sd=sd, alpha=self.alpha_per_comparison,
                         alternative=alternative, ratio=self.treatment_ratio,
                         var_factor=self.variance_factor)


def _package(ss: pc.SampleSize | None, d: Design, extra: dict) -> dict:
    if ss is None:
        raise ValueError("That lift can't reach the target power (check the direction for one-sided tests).")
    total = ss.n_control + ss.n_treatment * (d.n_variants - 1)
    return {
        "n_control": ss.n_control,
        "n_per_treatment_arm": ss.n_treatment,
        "total_users": total,
        "achieved_power": ss.achieved_power,
        **extra,
        "design": {**asdict(d), "alpha_per_comparison": d.alpha_per_comparison,
                   "variance_factor": round(d.variance_factor, 4),
                   "engine": "power_core (statsmodels)"},
    }


# ------------------------------------------------------------------ sample size
def sample_size_binary(baseline_rate: float, mde_relative: float, d: Design | None = None) -> dict:
    d = d or Design()
    d.validate()
    p1, p2 = baseline_rate, baseline_rate * (1 + mde_relative)
    if not 0 < p1 < 1 or not 0 < p2 < 1:
        raise ValueError("baseline_rate and baseline_rate*(1+mde_relative) must be in (0, 1)")
    if mde_relative == 0:
        raise ValueError("mde_relative cannot be 0")
    diff = p2 - p1
    ss = pc.solve_n(d.engine(pc.WALD, p1, None, diff), diff, d.power)
    return _package(ss, d, {"metric_type": "binary", "baseline_rate": p1, "target_rate": p2,
                            "mde_relative": mde_relative, "mde_absolute": diff})


def sample_size_continuous(baseline_mean: float, std: float, mde_relative: float,
                           d: Design | None = None) -> dict:
    d = d or Design()
    d.validate()
    if std <= 0:
        raise ValueError("std must be positive")
    if baseline_mean == 0 or mde_relative == 0:
        raise ValueError("baseline_mean and mde_relative must be non-zero")
    diff = baseline_mean * mde_relative
    ss = pc.solve_n(d.engine(pc.Z_IND, baseline_mean, std, diff), diff, d.power)
    return _package(ss, d, {"metric_type": "continuous", "baseline_mean": baseline_mean, "std": std,
                            "cv": std / abs(baseline_mean), "mde_relative": mde_relative,
                            "mde_absolute": diff})


# ------------------------------------------------------------------------ MDE
def mde_binary(baseline_rate: float, n_control: int, d: Design | None = None) -> dict:
    d = d or Design()
    d.validate()
    if not 0 < baseline_rate < 1:
        raise ValueError("baseline_rate must be in (0, 1)")
    diff = pc.solve_mde(d.engine(pc.WALD, baseline_rate, None), n_control, d.power, direction=1)
    if diff is None:
        return {"mde_relative": None, "note": "Not enough users to detect any feasible lift."}
    return {"mde_relative": diff / baseline_rate, "mde_absolute": diff,
            "baseline_rate": baseline_rate, "n_control": n_control}


def mde_continuous(baseline_mean: float, std: float, n_control: int, d: Design | None = None) -> dict:
    d = d or Design()
    d.validate()
    diff = pc.solve_mde(d.engine(pc.Z_IND, baseline_mean, std), n_control, d.power, direction=1)
    if diff is None:
        return {"mde_relative": None, "note": "Not enough users to detect any feasible lift."}
    return {"mde_relative": diff / abs(baseline_mean), "mde_absolute": diff,
            "baseline_mean": baseline_mean, "n_control": n_control}


def control_share(d: Design) -> float:
    """Fraction of experiment traffic that lands in control."""
    return 1 / (1 + d.treatment_ratio * (d.n_variants - 1))


METHODOLOGY = """\
# Sample size methodology

All sample sizes, powers and MDEs come from the Experiment Power Studio engine
(`power_core.py`, statsmodels), the same code as the calculator app.

* Binary metrics (did the user do X): two-proportion z-test,
  statsmodels `power_proportions_2indep`.
* Continuous metrics (how much per user): two-sample z-test, statsmodels `NormalIndPower`.
* Required n and MDE are found by root-finding on the statsmodels power function.
* Several treatment arms: Bonferroni, alpha / (number of treatment arms).
* Unequal allocation: treatment_ratio = n_treatment / n_control.
* CUPED: variance x (1 - rho^2); a test with n users behaves like n / (1 - rho^2).
  rho = correlation between the metric in the test window and the same metric in the
  preceding window of equal length, measured from history.

Duration estimates come from historical traffic: for each candidate duration D (whole weeks),
the eligible population is the distinct users who triggered the eligibility event in the last
D days, and the baseline is the user-level metric over those same D days. Both grow with D,
so they are recomputed per duration rather than extrapolated.

Assumptions and caveats
* Traffic and baselines are assumed to look like the lookback period (no seasonality shift,
  launches or marketing spikes).
* Durations are whole weeks to cover weekly seasonality.
* Novelty effects, ratio metrics with a non-user denominator, and clustered randomization
  are not handled here; use the calculator's other modes or the experimentation team.
"""
