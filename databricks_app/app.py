"""A/B test sample size calculator (fixed-horizon), built for Databricks Apps."""

import math
from statistics import NormalDist

import plotly.graph_objects as go
import streamlit as st

Z = NormalDist().inv_cdf


# ---------------------------------------------------------------- math ----
def per_arm_sizes(var_c, var_t, delta, alpha, power, sides, ratio, comparisons, rho):
    """Return (n_control, n_treatment_per_arm).

    n_c = (z_{1-a/s} + z_{1-b})^2 * (var_c + var_t / r) / delta^2 * (1 - rho^2)
    where r = n_t / n_c and a is Bonferroni-adjusted by the number of comparisons.
    """
    a = alpha / comparisons
    z = Z(1 - a / sides) + Z(power)
    n_c = z**2 * (var_c + var_t / ratio) / delta**2 * (1 - rho**2)
    return math.ceil(n_c), math.ceil(n_c * ratio)


def variances(metric, baseline, sd, delta):
    """Variances for control and treatment given an absolute effect delta."""
    if metric == "Conversion rate":
        p1, p2 = baseline, baseline + delta
        if not (0 < p2 < 1):
            return None
        return p1 * (1 - p1), p2 * (1 - p2)
    return sd**2, sd**2


# ------------------------------------------------------------------ UI ----
st.set_page_config(page_title="Sample Size Calculator", page_icon="🧪", layout="wide")
st.title("A/B test sample size calculator")
st.caption("Fixed-horizon test for one primary metric. Each treatment is compared with control.")

left, right = st.columns([1, 2], gap="large")

with left:
    st.subheader("Metric")
    metric = st.radio("Metric type", ["Conversion rate", "Continuous (mean)"], horizontal=True)

    if metric == "Conversion rate":
        baseline_pct = st.number_input("Baseline conversion rate (%)", 0.01, 99.99, 10.0, 0.1)
        baseline, sd = baseline_pct / 100, None
    else:
        baseline = st.number_input("Baseline mean", value=50.0, step=1.0)
        sd = st.number_input("Standard deviation", min_value=0.0001, value=20.0, step=1.0)

    mde_mode = st.radio("Minimum detectable effect as", ["Relative (%)", "Absolute"], horizontal=True)
    if mde_mode == "Relative (%)":
        mde_input = st.number_input("MDE (relative %, e.g. 5 = +5%)", 0.01, 1000.0, 5.0, 0.5)
        delta = baseline * mde_input / 100
    else:
        unit = "percentage points" if metric == "Conversion rate" else "metric units"
        mde_input = st.number_input(f"MDE ({unit})", 0.0001, value=0.5 if metric == "Conversion rate" else 2.0, step=0.1)
        delta = mde_input / 100 if metric == "Conversion rate" else mde_input

    st.subheader("Test design")
    c1, c2 = st.columns(2)
    alpha = c1.select_slider("Significance (α)", [0.01, 0.025, 0.05, 0.10], value=0.05)
    power = c2.select_slider("Power (1−β)", [0.70, 0.80, 0.85, 0.90, 0.95], value=0.80)
    sides = 2 if st.radio("Hypothesis", ["Two-sided", "One-sided"], horizontal=True) == "Two-sided" else 1

    variants = st.number_input("Number of groups (incl. control)", 2, 10, 2)
    k_treat = int(variants) - 1
    bonferroni = st.checkbox("Bonferroni-correct for multiple treatments", value=k_treat > 1, disabled=k_treat == 1)
    comparisons = k_treat if (bonferroni and k_treat > 1) else 1

    control_share = st.slider("Control share of traffic (%)", 5, 95, round(100 / variants)) / 100
    treat_share = (1 - control_share) / k_treat
    ratio = treat_share / control_share

    rho = st.slider("CUPED: expected pre/post correlation ρ", 0.0, 0.95, 0.0, 0.05,
                    help="Variance (and sample size) shrinks by a factor of 1 − ρ². Leave at 0 for no CUPED.")

    st.subheader("Traffic")
    daily = st.number_input("Eligible users per day", 1, value=10_000, step=1000)
    exposure = st.slider("Share of eligible traffic in the test (%)", 1, 100, 100) / 100

with right:
    v = variances(metric, baseline, sd, delta)
    if v is None:
        st.error("Baseline plus MDE falls outside 0–100%. Lower the MDE.")
        st.stop()

    n_c, n_t = per_arm_sizes(*v, delta, alpha, power, sides, ratio, comparisons, rho)
    total = n_c + k_treat * n_t
    days = math.ceil(total / (daily * exposure))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Control", f"{n_c:,}")
    m2.metric("Each treatment" if k_treat > 1 else "Treatment", f"{n_t:,}")
    m3.metric("Total users", f"{total:,}")
    m4.metric("Duration", f"{days:,} day{'s' if days != 1 else ''}")

    if metric == "Conversion rate":
        effect_txt = f"{baseline:.2%} → {baseline + delta:.2%} ({delta * 100:+.2f} pp, {delta / baseline:+.1%} relative)"
    else:
        rel = f", {delta / baseline:+.1%} relative" if baseline else ""
        effect_txt = f"{baseline:,.2f} → {baseline + delta:,.2f} ({delta:+,.2f}{rel})"
    st.markdown(f"**Effect to detect:** {effect_txt}")

    notes = []
    if comparisons > 1:
        notes.append(f"α per comparison = {alpha / comparisons:.4f} (Bonferroni, {comparisons} comparisons)")
    if rho > 0:
        notes.append(f"CUPED cuts sample size by {rho**2:.0%}")
    if days < 7:
        notes.append("Under a week: consider running at least 7 days to cover weekly seasonality")
    for n in notes:
        st.caption("• " + n)

    # Sample size vs MDE curve
    factors = [0.25 + 0.05 * i for i in range(56)]  # 0.25x .. 3.0x current MDE
    xs, ys = [], []
    for f in factors:
        d = delta * f
        vv = variances(metric, baseline, sd, d)
        if vv is None:
            continue
        nc, nt = per_arm_sizes(*vv, d, alpha, power, sides, ratio, comparisons, rho)
        x = (d / baseline * 100) if (mde_mode == "Relative (%)" and baseline) else (d * 100 if metric == "Conversion rate" else d)
        xs.append(x)
        ys.append(nc + k_treat * nt)

    cur_x = mde_input
    x_title = "MDE (relative %)" if mde_mode == "Relative (%)" else ("MDE (pp)" if metric == "Conversion rate" else "MDE (units)")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=2.5, color="#2E6FD8"),
                             hovertemplate=f"{x_title}: %{{x:.2f}}<br>Total users: %{{y:,.0f}}<extra></extra>"))
    fig.add_trace(go.Scatter(x=[cur_x], y=[total], mode="markers", marker=dict(size=11, color="#E4572E"),
                             hovertemplate=f"Current<br>{x_title}: %{{x:.2f}}<br>Total users: %{{y:,.0f}}<extra></extra>"))
    fig.update_layout(title="Total sample size vs. minimum detectable effect", showlegend=False,
                      xaxis_title=x_title, yaxis_title="Total users (log scale)", yaxis_type="log",
                      yaxis_dtick=1, yaxis_tickformat="~s",
                      height=420, margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(fig, width="stretch")

    with st.expander("Method"):
        st.latex(r"n_c = \frac{(z_{1-\alpha/s} + z_{1-\beta})^2\,(\sigma_c^2 + \sigma_t^2 / r)}{\Delta^2}\,(1-\rho^2), \qquad n_t = r\,n_c")
        st.markdown(
            "- σ² = p(1−p) for each arm's conversion rate (unpooled), or the given SD² for a continuous metric\n"
            "- r = treatment-to-control allocation ratio; s = 1 or 2 sides; α is divided by the number of comparisons with Bonferroni\n"
            "- Normal approximation, fixed horizon: look at the result only once, at the end. Peeking needs a sequential test (e.g. mSPRT)\n"
            "- Duration = total users ÷ (eligible users per day × share in test), rounded up"
        )
