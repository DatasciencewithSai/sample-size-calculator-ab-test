"""Headless UI tests (streamlit.testing.AppTest): every mode renders without errors,
form values only apply on Calculate, and the numbers shown match power_core / statsmodels.

Run from databricks_app/:  python -m pytest -q tests/test_app.py
"""

import itertools
import math
import os
import sys

import pytest
from statsmodels.stats.proportion import power_proportions_2indep
from streamlit.testing.v1 import AppTest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(HERE, "app.py")
sys.path.insert(0, HERE)
import power_core as pc  # noqa: E402


def new_app():
    at = AppTest.from_file(APP, default_timeout=90)
    at.run()
    assert not at.exception, at.exception
    return at


def metrics(at, prefix_labels=None):
    return [(m.label, m.value) for m in at.metric]


def tab_metrics(at, tab_index):
    return {m.label: m.value for m in at.tabs[tab_index].metric}


def calc(at, prefix):
    at.button(key=f"{prefix}_calc").click()
    at.run()
    assert not at.exception, at.exception


def num(s):
    return float(s.replace(",", "").split()[0].rstrip("%"))


# ------------------------------------------------------- the reported bug ----
def test_daily_volume_updates_duration_on_calculate():
    at = new_app()
    assert tab_metrics(at, 0)["Duration"] == "12 days"
    at.number_input(key="ab_daily").set_value(50_000)
    calc(at, "ab")
    assert tab_metrics(at, 0)["Duration"] == "3 days"
    at.number_input(key="ab_daily").set_value(2_000)
    at.number_input(key="ab_exposure").set_value(50.0)
    calc(at, "ab")
    assert tab_metrics(at, 0)["Duration"] == f"{math.ceil(115_526 / 1_000)} days"


def test_form_values_wait_for_calculate():
    at = new_app()
    at.number_input(key="ab_daily").set_value(50_000)
    at.run()  # no submit: results still use the committed value
    assert tab_metrics(at, 0)["Duration"] == "12 days"
    at.number_input(key="ab_daily").set_value(50_000)  # AppTest drops unsubmitted form edits on run()
    calc(at, "ab")
    assert tab_metrics(at, 0)["Duration"] == "3 days"


# ---------------------------------------------------- numbers match engine ----
def test_default_matches_statsmodels():
    at = new_app()
    m = tab_metrics(at, 0)
    n = int(num(m["Control"]))
    assert power_proportions_2indep(0.005, 0.10, n, return_results=False) >= 0.8
    assert power_proportions_2indep(0.005, 0.10, n - 1, return_results=False) < 0.8


def test_means_t_test_gpower_value():
    at = new_app()
    at.radio(key="ab_metric").set_value("Mean (continuous)").run()
    at.radio(key="ab_emode").set_value("Absolute").run()
    at.number_input(key="ab_base").set_value(0.0)
    at.number_input(key="ab_sd").set_value(1.0)
    at.number_input(key="ab_eff_abs2").set_value(0.5)
    calc(at, "ab")
    assert tab_metrics(at, 0)["Control"] == "64"  # G*Power: d = 0.5 -> 64 per group


def test_one_sided_needs_fewer_users():
    at = new_app()
    two = num(tab_metrics(at, 0)["Total users"])
    at.radio(key="ab_alt").set_value("larger").run()
    one = num(tab_metrics(at, 0)["Total users"])
    assert one < two


def test_unequal_allocation_and_multiple_treatments():
    at = new_app()
    at.number_input(key="ab_k").set_value(3)
    at.number_input(key="ab_ratio").set_value(0.5)
    calc(at, "ab")
    m = tab_metrics(at, 0)
    c, t, total = num(m["Control"]), num(m["Each treatment"]), num(m["Total users"])
    assert t == math.ceil(c * 0.5 - 1e-9) and total == c + 3 * t
    d = pc.Design(pc.WALD, baseline=0.10, alpha=0.05 / 3, ratio=0.5)
    assert pc.solve_n(d, 0.005, 0.8).n_control == c


def test_solve_power_from_traffic():
    at = new_app()
    at.radio(key="ab_solve").set_value("Power").run()
    at.radio(key="ab_nsrc").set_value("Daily traffic × test length").run()
    at.number_input(key="ab_days").set_value(14)
    calc(at, "ab")
    m = tab_metrics(at, 0)
    # 14 days × 10k users, 50/50 -> 70k per group
    expected = power_proportions_2indep(0.005, 0.10, 70_000, return_results=False)
    assert num(m["Power"]) == pytest.approx(expected * 100, abs=0.06)
    assert m["Duration"] == "14 days"


def test_solve_mde_round_trip():
    at = new_app()
    at.radio(key="ab_solve").set_value("Minimum detectable effect").run()
    at.number_input(key="ab_ngiven").set_value(57_763)
    calc(at, "ab")
    m = tab_metrics(at, 0)
    assert num(m["MDE (absolute)"].replace("+", "")) == pytest.approx(0.5, abs=0.002)  # 0.5 pp, as in default


def test_non_inferiority_flow():
    at = new_app()
    at.radio(key="ab_ttype_wald").set_value("Non-inferiority").run()
    at.radio(key="ab_emode").set_value("Absolute").run()
    at.number_input(key="ab_eff_abs2").set_value(0.0)
    at.number_input(key="ab_margin").set_value(1.0)
    at.number_input(key="ab_alpha").set_value(0.025)
    at.number_input(key="ab_power").set_value(0.9)
    calc(at, "ab")
    # hand formula with p = 0.10, margin 1 pp: (1.96 + 1.2816)^2 * 2 * 0.09 / 0.0001 = 18,914
    assert num(tab_metrics(at, 0)["Control"]) == pytest.approx(18_914, abs=2)


def test_paired_tab_gpower():
    at = new_app()
    at.radio(key="one_metric").set_value("Mean (paired / one-sample)").run()
    at.number_input(key="one_sd").set_value(1.0)
    at.number_input(key="one_eff_abs").set_value(0.5)
    calc(at, "one")
    assert tab_metrics(at, 1)["Pairs / users"] == "34"  # G*Power paired d = 0.5


def test_anova_tab_gpower():
    at = new_app()
    at.text_input(key="mg_means").set_value("0, 0.30619, 0.61237")  # f = 0.25 with SD 1
    at.number_input(key="mg_sd").set_value(1.0)
    calc(at, "mg")
    m = tab_metrics(at, 2)
    assert m["Per group"] == "53" and m["Total users"] == "159"  # G*Power: 159 total


def test_chisq_tab_and_bad_input():
    at = new_app()
    at.radio(key="mg_metric").set_value("Proportion — χ² test, 2 × k table (GofChisquarePower)").run()
    assert not at.exception
    at.text_input(key="mg_rates").set_value("10, abc")
    calc(at, "mg")
    assert any("comma" in e.value for e in at.tabs[2].error)


def test_validation_messages():
    at = new_app()
    at.number_input(key="ab_eff_rel").set_value(0.0)
    calc(at, "ab")
    assert any("effect is 0" in e.value for e in at.tabs[0].error)
    at.radio(key="ab_alt").set_value("larger").run()
    at.number_input(key="ab_eff_rel").set_value(-5.0)
    calc(at, "ab")
    assert any("other way" in e.value for e in at.tabs[0].error)


# ---------------------------------------------- sweep every mode combination ----
SWEEP = list(itertools.product(
    ["Proportion (conversion rate)", "Mean (continuous)"],
    ["Sample size", "Power", "Minimum detectable effect"],
    ["two-sided", "larger", "smaller"],
    ["Relative (%)", "Absolute"],
))


@pytest.mark.parametrize("metric,solve,alt,emode", SWEEP)
def test_two_group_sweep(metric, solve, alt, emode):
    at = new_app()
    at.radio(key="ab_metric").set_value(metric).run()
    at.radio(key="ab_solve").set_value(solve).run()
    at.radio(key="ab_alt").set_value(alt).run()
    at.radio(key="ab_emode").set_value(emode).run()
    if alt == "smaller" and solve != "Minimum detectable effect":
        key = "ab_eff_rel" if emode == "Relative (%)" else "ab_eff_abs2"
        at.number_input(key=key).set_value(-at.number_input(key=key).value)
        calc(at, "ab")
    assert not at.exception
    assert not at.tabs[0].error, [e.value for e in at.tabs[0].error]
    assert len(at.tabs[0].metric) == 4


@pytest.mark.parametrize("metric,solve", list(itertools.product(
    ["Proportion vs. benchmark", "Mean (paired / one-sample)"],
    ["Sample size", "Power", "Minimum detectable effect"])))
def test_one_group_sweep(metric, solve):
    at = new_app()
    at.radio(key="one_metric").set_value(metric).run()
    at.radio(key="one_solve").set_value(solve).run()
    assert not at.exception
    assert not at.tabs[1].error, [e.value for e in at.tabs[1].error]


@pytest.mark.parametrize("method", ["Arcsine / Cohen's h z-test (NormalIndPower)"])
def test_cohen_h_method(method):
    at = new_app()
    at.selectbox(key="ab_method_p").set_value(method).run()
    assert not at.exception and not at.tabs[0].error
    d = pc.Design(pc.COHEN_H, baseline=0.10)
    assert num(tab_metrics(at, 0)["Control"]) == pc.solve_n(d, 0.005, 0.8).n_control
