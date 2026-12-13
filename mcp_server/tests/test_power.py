"""The MCP math must match the calculator: same engine, same answers."""

import math
from pathlib import Path

import pytest

from core import power as pw
from core import power_core as pc

REPO = Path(__file__).resolve().parents[2]


def test_power_core_matches_calculator():
    """mcp_server/core/power_core.py is a copy of databricks_app/power_core.py; keep them identical."""
    calc = REPO / "databricks_app" / "power_core.py"
    if not calc.exists():
        pytest.skip("calculator app not present (deployed app folder only)")
    ours = Path(pw.__file__).with_name("power_core.py")
    assert ours.read_text() == calc.read_text(), (
        "power_core.py drifted: copy databricks_app/power_core.py to mcp_server/core/power_core.py"
    )


def test_binary_matches_engine_directly():
    out = pw.sample_size_binary(0.05, 0.05)
    ref = pc.solve_n(pc.Design(method=pc.WALD, baseline=0.05), 0.0025, 0.8)
    assert out["n_control"] == ref.n_control
    assert 120_000 < out["n_control"] < 124_000  # standard calculators: ~122k per arm


def test_continuous_matches_engine_directly():
    out = pw.sample_size_continuous(2.0, 2.5, 0.03)
    ref = pc.solve_n(pc.Design(method=pc.Z_IND, baseline=2.0, sd=2.5), 0.06, 0.8)
    assert out["n_control"] == ref.n_control
    assert out["achieved_power"] >= 0.8


def test_cuped_scales_by_one_minus_rho_squared():
    base = pw.sample_size_continuous(5, 4, 0.02)["n_control"]
    cuped = pw.sample_size_continuous(5, 4, 0.02, pw.Design(cuped_rho=math.sqrt(0.5)))["n_control"]
    assert abs(cuped / base - 0.5) < 0.001


def test_bonferroni_for_three_variants():
    d = pw.Design(n_variants=3)
    assert d.alpha_per_comparison == pytest.approx(0.025)
    three = pw.sample_size_binary(0.1, 0.05, d)
    assert three["n_control"] > pw.sample_size_binary(0.1, 0.05)["n_control"]
    assert three["total_users"] == three["n_control"] + 2 * three["n_per_treatment_arm"]


def test_unequal_allocation():
    out = pw.sample_size_continuous(10, 8, 0.05, pw.Design(treatment_ratio=2))
    assert out["n_per_treatment_arm"] == math.ceil(out["n_control"] * 2 - 1e-9)


def test_one_sided_needs_fewer_users():
    assert (pw.sample_size_binary(0.1, 0.05, pw.Design(two_sided=False))["n_control"]
            < pw.sample_size_binary(0.1, 0.05)["n_control"])


@pytest.mark.parametrize("p,m", [(0.02, 0.1), (0.3, 0.03)])
def test_mde_binary_round_trip(p, m):
    n = pw.sample_size_binary(p, m)["n_control"]
    assert pw.mde_binary(p, n)["mde_relative"] == pytest.approx(m, rel=0.01)


def test_mde_continuous_round_trip():
    n = pw.sample_size_continuous(3.0, 2.0, 0.04)["n_control"]
    assert pw.mde_continuous(3.0, 2.0, n)["mde_relative"] == pytest.approx(0.04, rel=0.01)


def test_bad_inputs_raise():
    with pytest.raises(ValueError):
        pw.sample_size_binary(1.2, 0.05)
    with pytest.raises(ValueError):
        pw.sample_size_binary(0.6, 1.0)
    with pytest.raises(ValueError):
        pw.sample_size_continuous(1, 0, 0.05)
