"""Tests for power_core: published reference values, agreement with statsmodels'
own solve_power, round trips, and planning edge cases.

Run from databricks_app/:  python -m pytest -q
"""

import math
import os
import sys

import pytest
from statsmodels.stats.power import NormalIndPower, TTestIndPower, TTestPower
from statsmodels.stats.proportion import power_proportions_2indep, proportion_effectsize

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import power_core as pc  # noqa: E402

ALTS = ["two-sided", "larger", "smaller"]


def signed(alt, x):
    return -x if alt == "smaller" else x


# ------------------------------------------------- published reference values ----
@pytest.mark.parametrize("alt,expected", [("two-sided", 64), ("larger", 51)])
def test_two_sample_t_matches_gpower(alt, expected):
    # G*Power: d = 0.5, alpha = .05, power = .80 -> 64 per group (two-tailed), 51 (one-tailed)
    d = pc.Design(pc.T_IND, baseline=0, sd=1, alternative=alt)
    assert pc.solve_n(d, 0.5, 0.80).n_control == expected


def test_paired_t_matches_gpower():
    # G*Power: paired t, dz = 0.5, two-tailed, power .80 -> 34 pairs
    d = pc.Design(pc.T_PAIRED, baseline=0, sd=1)
    res = pc.solve_n(d, 0.5, 0.80)
    assert res.n_control == 34 and res.n_treatment == 0


def test_anova_matches_gpower():
    # G*Power: one-way ANOVA, f = 0.25, k = 3, alpha .05, power .80 -> total 159 (53 per group).
    # statsmodels solves total n = 157.2; equal groups round up to 53 each.
    n = pc.anova_solve(3, 0.05, f=0.25, power=0.80)
    assert n == pytest.approx(157.19, abs=0.01)
    assert math.ceil(n / 3) * 3 == 159


@pytest.mark.parametrize("k,expected", [(2, 88), (3, 108)])
def test_chisquare_matches_gpower(k, expected):
    # G*Power: chi-square, w = 0.3, alpha .05, power .80 -> 88 (df = 1), 108 (df = 2)
    assert math.ceil(pc.chisq_solve(k, 0.05, w=0.3, power=0.80)) == expected


def test_cohens_h_matches_cohen_table():
    # Cohen (1988): h = 0.2, two-sided alpha .05, power .80 -> n = 392.4 per group
    d = pc.Design(pc.COHEN_H, baseline=0.5)
    pt = math.sin(math.asin(math.sqrt(0.5)) + 0.1) ** 2  # h = 0.2
    assert pc.solve_n(d, pt - 0.5, 0.80).n_control == 393


# ----------------------------------------- agreement with statsmodels.solve_power ----
@pytest.mark.parametrize("alt", ALTS)
@pytest.mark.parametrize("ratio", [0.5, 1.0, 2.0, 3.0])
def test_t_ind_agrees_with_statsmodels(alt, ratio):
    d = pc.Design(pc.T_IND, baseline=100, sd=20, alternative=alt, ratio=ratio)
    diff = signed(alt, 5)
    ours = pc.solve_n(d, diff, 0.8)
    # statsmodels group 1 = treatment, ratio = n_control / n_treatment
    nt = TTestIndPower().solve_power(diff / 20, alpha=0.05, power=0.8, ratio=1 / ratio, alternative=alt)
    # integers: n_control is rounded up and n_treatment = ceil(ratio * n_control), so allow ratio + 1
    assert ours.n_treatment == pytest.approx(nt, abs=ratio + 1)
    assert ours.achieved_power >= 0.8


@pytest.mark.parametrize("alt", ALTS)
def test_cohen_h_agrees_with_statsmodels(alt):
    d = pc.Design(pc.COHEN_H, baseline=0.10, alternative=alt)
    diff = signed(alt, 0.01)
    h = proportion_effectsize(0.10 + diff, 0.10)
    n = NormalIndPower().solve_power(h, alpha=0.05, power=0.8, ratio=1, alternative=alt)
    assert pc.solve_n(d, diff, 0.8).n_control == math.ceil(n)


@pytest.mark.parametrize("alt", ALTS)
def test_paired_agrees_with_statsmodels(alt):
    d = pc.Design(pc.T_PAIRED, baseline=0, sd=10, alternative=alt)
    diff = signed(alt, 3)
    n = TTestPower().solve_power(diff / 10, alpha=0.05, power=0.9, alternative=alt)
    assert pc.solve_n(d, diff, 0.9).n_control == math.ceil(n)


def test_wald_power_is_statsmodels_power():
    d = pc.Design(pc.WALD, baseline=0.10)
    assert pc.power(d, 14749, 0.01) == pytest.approx(
        power_proportions_2indep(0.01, 0.10, 14749, return_results=False), abs=1e-12)


def test_one_prop_uses_statsmodels_one_sample():
    d = pc.Design(pc.ONE_PROP, baseline=0.5)
    h = proportion_effectsize(0.55, 0.5)
    n = NormalIndPower().solve_power(h, alpha=0.05, power=0.8, ratio=0)
    assert pc.solve_n(d, 0.05, 0.8).n_control == math.ceil(n)


# --------------------------------------------------------- textbook formulas ----
def test_wald_close_to_hand_formula():
    # 10% -> 11%, two-sided .05, power .80. Unpooled normal formula: 14,748.05 per group
    d = pc.Design(pc.WALD, baseline=0.10)
    res = pc.solve_n(d, 0.01, 0.80)
    assert abs(res.n_control - 14748.05) < 15
    assert pc.normal_approx_n_control(d, 0.01, 0.80) == pytest.approx(14748.05, abs=0.1)


def test_non_inferiority_proportions_hand_formula():
    # NI margin 1 pp, true diff 0, p = 0.2, one-sided alpha .025, power .9
    # n = (z.975 + z.90)^2 * 2 p q / m^2 = 33,623.75 per group
    d = pc.Design(pc.WALD, baseline=0.2, alpha=0.025, alternative="larger", margin=0.01)
    res = pc.solve_n(d, 0.0, 0.9)
    assert res.n_control == 33624


def test_non_inferiority_means_vs_normal():
    # NI for means: margin 2, SD 10, true diff 0, one-sided .025, power .8
    # normal approx: 2 (1.96 + 0.8416)^2 * 100 / 4 = 392.4; t-test adds ~1
    d = pc.Design(pc.T_IND, baseline=50, sd=10, alpha=0.025, alternative="larger", margin=2)
    res = pc.solve_n(d, 0.0, 0.8)
    assert 393 <= res.n_control <= 395


def test_chisquare_two_groups_close_to_pooled_z():
    # a 2 x 2 chi-square test is the pooled two-proportion z-test (two-sided)
    w = pc.cohens_w_rates([0.10, 0.11])
    n_total = pc.chisq_solve(2, 0.05, w=w, power=0.8)
    z_n = pc.solve_n(pc.Design(pc.WALD, baseline=0.10), 0.01, 0.8).total
    assert n_total == pytest.approx(z_n, rel=0.005)


# ---------------------------------------------------------------- round trips ----
@pytest.mark.parametrize("method,baseline,sd,diff", [
    (pc.WALD, 0.10, None, 0.012), (pc.COHEN_H, 0.30, None, -0.02),
    (pc.T_IND, 40.0, 15.0, 1.5), (pc.Z_IND, 40.0, 15.0, -2.0), (pc.T_PAIRED, 0.0, 5.0, 0.8),
])
@pytest.mark.parametrize("ratio", [1.0, 1.7])
def test_solve_n_is_minimal(method, baseline, sd, diff, ratio):
    alt = "two-sided"
    d = pc.Design(method, baseline=baseline, sd=sd, alternative=alt, ratio=ratio)
    res = pc.solve_n(d, diff, 0.85)
    assert res.achieved_power >= 0.85
    if not d.one_group:
        # one fewer control user (with treatment rounded the same way) falls short
        smaller_c = res.n_control - 1
        assert pc.power(d, smaller_c, diff, math.ceil(smaller_c * ratio - 1e-9)) < 0.85
    else:
        assert pc.power(d, res.n_control - 1, diff) < 0.85


@pytest.mark.parametrize("method,baseline,sd", [
    (pc.WALD, 0.05, None), (pc.COHEN_H, 0.05, None), (pc.ONE_PROP, 0.05, None),
    (pc.T_IND, 10.0, 4.0), (pc.Z_IND, 10.0, 4.0), (pc.T_PAIRED, 0.0, 4.0),
])
@pytest.mark.parametrize("alt", ALTS)
def test_mde_round_trip(method, baseline, sd, alt):
    d = pc.Design(method, baseline=baseline, sd=sd, alternative=alt, ratio=1.5)
    mde = pc.solve_mde(d, 5000, 0.8)
    assert mde is not None
    assert (mde < 0) == (alt == "smaller")
    assert pc.power(d, 5000, mde) == pytest.approx(0.8, abs=1e-6)


def test_mde_two_sided_decrease():
    d = pc.Design(pc.WALD, baseline=0.10)
    up, down = pc.solve_mde(d, 10000, 0.8, +1), pc.solve_mde(d, 10000, 0.8, -1)
    assert up > 0 > down
    assert abs(down) < up  # variance shrinks as p moves toward 0, so a drop is easier to detect


def test_mde_non_inferiority_can_be_negative():
    d = pc.Design(pc.WALD, baseline=0.2, alpha=0.025, alternative="larger", margin=0.02)
    mde = pc.solve_mde(d, 20000, 0.8)
    assert -0.02 < mde < 0  # with lots of data even a small true drop can be shown non-inferior


def test_power_given_n_monotone():
    d = pc.Design(pc.T_IND, baseline=0, sd=1)
    ps = [pc.power(d, n, 0.2) for n in (50, 100, 200, 400, 800)]
    assert ps == sorted(ps) and ps[0] < 0.5 < ps[-1]


# ------------------------------------------------------- planning & edge cases ----
def test_cuped_scales_sample_size():
    base = pc.Design(pc.T_IND, baseline=0, sd=1)
    cuped = pc.Design(pc.T_IND, baseline=0, sd=1, var_factor=1 - 0.6 ** 2)
    n0, n1 = pc.solve_n(base, 0.1, 0.8).n_control, pc.solve_n(cuped, 0.1, 0.8).n_control
    assert n1 == pytest.approx(n0 * 0.64, rel=0.01)


def test_wrong_direction_is_unreachable():
    d = pc.Design(pc.WALD, baseline=0.1, alternative="larger")
    assert pc.solve_n(d, -0.01, 0.8) is None


def test_mde_out_of_range_returns_none():
    d = pc.Design(pc.WALD, baseline=0.995, alternative="larger")
    assert pc.solve_mde(d, 50, 0.99) is None


def test_huge_effect_returns_minimum_sample():
    d = pc.Design(pc.Z_IND, baseline=0, sd=1)
    res = pc.solve_n(d, 5.0, 0.8)
    assert res.n_control == 1 and res.achieved_power >= 0.8


@pytest.mark.parametrize("kwargs", [
    dict(method=pc.WALD, baseline=1.2), dict(method=pc.T_IND, baseline=1, sd=0),
    dict(method=pc.WALD, baseline=0.1, alternative="two-sided", margin=0.01),
    dict(method=pc.COHEN_H, baseline=0.1, alternative="larger", margin=0.01),
    dict(method=pc.WALD, baseline=0.1, alternative="both"),
])
def test_invalid_designs_raise(kwargs):
    with pytest.raises(ValueError):
        pc.Design(**kwargs)


def test_days_needed():
    assert pc.days_needed(115_520, 10_000) == 12
    assert pc.days_needed(115_520, 50_000) == 3
    assert pc.days_needed(100, 10, exposure=0.5) == 20


def test_effect_sizes():
    assert pc.cohens_f([10, 10, 10], 5) == 0
    assert pc.cohens_f([0, 1], 1) == pytest.approx(0.5)
    assert pc.cohens_w_rates([0.1, 0.1, 0.1]) == pytest.approx(0)
