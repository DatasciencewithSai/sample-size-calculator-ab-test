"""Headless UI tests (streamlit.testing.AppTest) for the story UI: every view and mode renders,
inputs apply on Calculate, and the numbers shown match power_core / statsmodels / G*Power.

Run from databricks_app/:  python -m pytest -q tests/test_app.py
"""

import html as htmllib
import itertools
import math
import os
import re
import sys

import pytest
from statsmodels.stats.proportion import power_proportions_2indep
from streamlit.testing.v1 import AppTest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(HERE, "app.py")
sys.path.insert(0, HERE)
import power_core as pc  # noqa: E402

KPI_RE = re.compile(r'data-kpi="([^"]+)".*?class="value">(.*?)</div>', re.S)


def new_app(view=None):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    if view:
        at.radio(key="nav").set_value(view).run()
    assert not at.exception, at.exception
    return at


def kpis(at):
    out = {}
    for m in at.markdown:
        if 'class="kpis"' in m.value:
            out.update({k: htmllib.unescape(v) for k, v in KPI_RE.findall(m.value)})
    return out


def errors(at):
    return [m.value for m in at.markdown if m.value.startswith('<div class="errcard"')]


def headline(at):
    return next((m.value for m in at.markdown if 'class="headline"' in m.value), "")


def calc(at, prefix):
    at.button(key=f"{prefix}_calc").click()
    at.run()
    assert not at.exception, at.exception


def seg(at, key, value):
    at.button_group(key=key).set_value(value).run()
    assert not at.exception, at.exception


def num(s):
    return float(s.replace(",", "").replace("+", "").split()[0].rstrip("%"))


# ------------------------------------------------------- the reported bug ----
def test_daily_volume_updates_duration_on_calculate():
    at = new_app()
    assert kpis(at)["Duration"] == "12 days"
    at.number_input(key="ab_daily").set_value(50_000)
    calc(at, "ab")
    assert kpis(at)["Duration"] == "3 days"
    at.number_input(key="ab_daily").set_value(2_000)
    at.number_input(key="ab_exposure").set_value(50.0)
    calc(at, "ab")
    assert kpis(at)["Duration"] == f"{math.ceil(115_526 / 1_000)} days"


def test_story_headline_and_verdict():
    at = new_app()
    h = headline(at)
    assert "115,526 users" in h and "12 days" in h and "Ready to run" in h


# ---------------------------------------------------- numbers match engine ----
def test_default_matches_statsmodels():
    n = int(num(kpis(new_app())["Control"]))
    assert power_proportions_2indep(0.005, 0.10, n, return_results=False) >= 0.8
    assert power_proportions_2indep(0.005, 0.10, n - 1, return_results=False) < 0.8


def test_means_t_test_gpower_value():
    at = new_app()
    seg(at, "ab_metric", "Average (mean)")
    seg(at, "ab_emode", "Absolute")
    at.number_input(key="ab_base_m").set_value(0.0)
    at.number_input(key="ab_sd").set_value(1.0)
    at.number_input(key="ab_eff_abs_m").set_value(0.5)
    calc(at, "ab")
    assert kpis(at)["Control"] == "64"  # G*Power: d = 0.5 -> 64 per group


def test_one_sided_needs_fewer_users():
    at = new_app()
    two = num(kpis(at)["Total users"])
    seg(at, "ab_alt", "> Greater")
    assert num(kpis(at)["Total users"]) < two


def test_unequal_allocation_and_multiple_treatments():
    at = new_app()
    at.number_input(key="ab_k").set_value(3)
    at.number_input(key="ab_ratio").set_value(0.5)
    calc(at, "ab")
    k = kpis(at)
    c, total = num(k["Control"]), num(k["Total users"])
    t = math.ceil(c * 0.5 - 1e-9)
    assert total == c + 3 * t
    d = pc.Design(pc.WALD, baseline=0.10, alpha=0.05 / 3, ratio=0.5)
    assert pc.solve_n(d, 0.005, 0.8).n_control == c


def test_solve_power_from_traffic():
    at = new_app()
    seg(at, "ab_solve", "Power")
    seg(at, "ab_nsrc", "Traffic × days")
    at.number_input(key="ab_days").set_value(14)
    calc(at, "ab")
    k = kpis(at)
    expected = power_proportions_2indep(0.005, 0.10, 70_000, return_results=False)
    assert num(k["Power"]) == pytest.approx(expected * 100, abs=0.6)
    assert k["Duration"] == "14 days"


def test_solve_mde_round_trip():
    at = new_app()
    seg(at, "ab_solve", "MDE")
    at.number_input(key="ab_ngiven").set_value(57_763)
    calc(at, "ab")
    assert num(kpis(at)["Detectable change"]) == pytest.approx(0.5, abs=0.006)  # 0.5 pp, as in default


def test_non_inferiority_flow():
    at = new_app()
    seg(at, "ab_ttype_wald", "Non-inferiority")
    seg(at, "ab_emode", "Absolute")
    at.number_input(key="ab_eff_abs_p").set_value(0.0)
    at.number_input(key="ab_margin").set_value(1.0)
    at.number_input(key="ab_alpha").set_value(0.025)
    at.number_input(key="ab_power").set_value(0.9)
    calc(at, "ab")
    # hand formula with p = 0.10, margin 1 pp: (1.96 + 1.2816)^2 * 2 * 0.09 / 0.0001 = 18,914
    assert num(kpis(at)["Control"]) == pytest.approx(18_914, abs=2)
    assert "no worse than control" in headline(at)


def test_paired_view_gpower():
    at = new_app("one")
    seg(at, "one_metric", "Paired mean")
    at.number_input(key="one_sd").set_value(1.0)
    at.number_input(key="one_eff_abs").set_value(0.5)
    calc(at, "one")
    assert kpis(at)["Users needed"] == "34"  # G*Power paired d = 0.5


def test_multi_view_anova_gpower():
    at = new_app("multi")
    at.text_input(key="mg_means").set_value("0, 0.30619, 0.61237")  # f = 0.25 with SD 1
    at.number_input(key="mg_sd").set_value(1.0)
    calc(at, "mg")
    k = kpis(at)
    assert k["Users per group"] == "53" and k["Total users"] == "159"  # G*Power: 159 total


def test_multi_view_chisq_and_bad_input():
    at = new_app("multi")
    seg(at, "mg_metric", "Conversion (χ²)")
    assert kpis(at)["Total users"]
    at.text_input(key="mg_rates").set_value("10, abc")
    calc(at, "mg")
    assert any("comma" in e for e in errors(at))


def test_methods_view():
    at = new_app("methods")
    assert any("statsmodels" in m.value for m in at.markdown)


def test_validation_messages():
    at = new_app()
    at.number_input(key="ab_eff_rel_p").set_value(0.0)
    calc(at, "ab")
    assert any("change is 0" in e for e in errors(at))
    seg(at, "ab_alt", "> Greater")
    at.number_input(key="ab_eff_rel_p").set_value(-5.0)
    calc(at, "ab")
    assert any("other way" in e for e in errors(at))


# ---------------------------------------------- sweep every mode combination ----
SWEEP = list(itertools.product(
    ["Conversion rate", "Average (mean)"],
    ["Sample size", "Power", "MDE"],
    ["≠ Two-sided", "> Greater", "< Less"],
    ["Relative %", "Absolute"],
))


@pytest.mark.parametrize("metric,solve,alt,emode", SWEEP)
def test_two_group_sweep(metric, solve, alt, emode):
    at = new_app()
    seg(at, "ab_metric", metric)
    seg(at, "ab_solve", solve)
    seg(at, "ab_alt", alt)
    seg(at, "ab_emode", emode)
    if alt == "< Less" and solve != "MDE":
        sfx = "p" if metric == "Conversion rate" else "m"
        key = f"ab_eff_rel_{sfx}" if emode == "Relative %" else f"ab_eff_abs_{sfx}"
        at.number_input(key=key).set_value(-at.number_input(key=key).value)
        calc(at, "ab")
    assert not errors(at), errors(at)
    assert len(kpis(at)) == 4


@pytest.mark.parametrize("metric,solve", list(itertools.product(
    ["Rate vs. benchmark", "Paired mean"], ["Sample size", "Power", "MDE"])))
def test_one_group_sweep(metric, solve):
    at = new_app("one")
    seg(at, "one_metric", metric)
    seg(at, "one_solve", solve)
    assert not errors(at), errors(at)
    assert len(kpis(at)) == 4


def test_cohen_h_method():
    at = new_app()
    at.selectbox(key="ab_method_p").set_value("Arcsine (Cohen's h) z-test").run()
    assert not at.exception and not errors(at)
    d = pc.Design(pc.COHEN_H, baseline=0.10)
    assert num(kpis(at)["Control"]) == pc.solve_n(d, 0.005, 0.8).n_control
