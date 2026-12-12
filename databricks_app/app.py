"""Experiment sample size & power calculator — Databricks App (Streamlit + statsmodels)."""

from __future__ import annotations

import io
import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import power_core as pc

st.set_page_config(page_title="Experiment Power Calculator", page_icon="🧪", layout="wide")

BLUE, ORANGE, GREY = "#2E6FD8", "#E4572E", "#8A8F98"
ALT_LABELS = {
    "two-sided": "Two-sided (treatment ≠ control)",
    "larger": "One-sided: treatment > control",
    "smaller": "One-sided: treatment < control",
}
SOLVE_OPTIONS = ["Sample size", "Power", "Minimum detectable effect"]


# ------------------------------------------------------------------ helpers ----
def fmt_int(x) -> str:
    return f"{int(x):,}"


def fmt_days(n: int) -> str:
    return f"{n:,} day" + ("" if n == 1 else "s")


def fmt_effect(is_prop: bool, diff: float, baseline: float | None) -> str:
    if is_prop:
        rel = f", {diff / baseline:+.1%} relative" if baseline else ""
        return f"{diff * 100:+.3g} pp{rel}"
    rel = f", {diff / baseline:+.1%} relative" if baseline else ""
    return f"{diff:+,.4g}{rel}"


def chart_layout(fig: go.Figure, title: str, x_title: str, y_title: str, log_y=False, y_pct=False):
    fig.update_layout(
        title=title, showlegend=False, height=360, margin=dict(l=10, r=10, t=50, b=10),
        xaxis_title=x_title, yaxis_title=y_title, hovermode="x unified",
    )
    if log_y:
        fig.update_yaxes(type="log", dtick=1, tickformat="~s")
    if y_pct:
        fig.update_yaxes(tickformat=".0%", range=[0, 1.02])
    return fig


def download_plan(rows: list[tuple[str, str]], key: str):
    df = pd.DataFrame(rows, columns=["Item", "Value"])
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    st.download_button("Download plan (CSV)", buf.getvalue(), file_name="experiment_plan.csv",
                       mime="text/csv", key=key)


# --------------------------------------------------- two-group & one-group UI ----
def design_tab(tab_key: str, one_group: bool):
    p = tab_key  # widget-key prefix

    # Selectors outside the form apply immediately because they change which inputs are shown.
    c1, c2, c3 = st.columns(3)
    if one_group:
        metric = c1.radio("Metric", ["Proportion vs. benchmark", "Mean (paired / one-sample)"],
                          key=f"{p}_metric", horizontal=True)
        is_prop = metric.startswith("Proportion")
        method = pc.ONE_PROP if is_prop else pc.T_PAIRED
        c2.caption("Test")
        c2.markdown("One-sample z-test, arcsine (statsmodels `NormalIndPower`, ratio=0)" if is_prop
                    else "Paired / one-sample t-test (statsmodels `TTestPower`)")
        test_type = "Standard"
    else:
        metric = c1.radio("Metric", ["Proportion (conversion rate)", "Mean (continuous)"],
                          key=f"{p}_metric", horizontal=True)
        is_prop = metric.startswith("Proportion")
        if is_prop:
            m_label = c2.selectbox("Test", [
                "Two-proportion z-test (power_proportions_2indep)",
                "Arcsine / Cohen's h z-test (NormalIndPower)"], key=f"{p}_method_p")
            method = pc.WALD if m_label.startswith("Two-proportion") else pc.COHEN_H
        else:
            m_label = c2.selectbox("Test", [
                "Two-sample t-test (TTestIndPower)", "Two-sample z-test (NormalIndPower)"], key=f"{p}_method_m")
            method = pc.T_IND if m_label.startswith("Two-sample t") else pc.Z_IND
        ni_allowed = method != pc.COHEN_H
        test_type = c3.radio("Hypothesis type", ["Standard", "Non-inferiority"] if ni_allowed else ["Standard"],
                             key=f"{p}_ttype_{method}", horizontal=True,
                             help="Non-inferiority: H0 treatment − control ≤ −margin vs H1 > −margin (one-sided).")

    c4, c5, c6 = st.columns(3)
    solve_for = c4.radio("Solve for", SOLVE_OPTIONS, key=f"{p}_solve", horizontal=True)
    if test_type == "Non-inferiority":
        alternative = "larger"
        c5.markdown("**Alternative:** one-sided, treatment > control − margin")
    else:
        alternative = c5.radio("Alternative hypothesis", list(ALT_LABELS), format_func=ALT_LABELS.get,
                               key=f"{p}_alt")
    effect_mode = "Absolute"
    if method != pc.T_PAIRED:
        effect_mode = c6.radio("Effect entered as", ["Relative (%)", "Absolute"], key=f"{p}_emode",
                               horizontal=True)
    n_source = "Per-group sample size"
    direction = 1
    if solve_for != "Sample size":
        n_source = c6.radio("Sample size from", ["Per-group sample size", "Daily traffic × test length"],
                            key=f"{p}_nsrc", horizontal=True)
        if solve_for == "Minimum detectable effect" and alternative == "two-sided" and test_type == "Standard":
            direction = 1 if c4.radio("Effect direction", ["Increase", "Decrease"], key=f"{p}_dir",
                                      horizontal=True) == "Increase" else -1

    # ------------------------------------------------------------------ form ----
    with st.form(f"{p}_form"):
        st.caption("Change the numbers, then press **Calculate** (or Enter in any field).")
        f1, f2, f3 = st.columns(3)

        with f1:
            st.markdown("**Metric**")
            if is_prop:
                base_lbl = "Benchmark rate (%)" if one_group else "Control conversion rate (%)"
                baseline = st.number_input(base_lbl, 0.01, 99.99, 10.0, 0.1, key=f"{p}_base") / 100
                sd = None
            elif method == pc.T_PAIRED:
                baseline = 0.0
                sd = st.number_input("SD of the paired differences", 0.0001, value=10.0, step=1.0, key=f"{p}_sd")
            else:
                baseline = st.number_input("Control mean", value=50.0, step=1.0, key=f"{p}_base")
                sd = st.number_input("Standard deviation (per user)", 0.0001, value=20.0, step=1.0, key=f"{p}_sd")

            if solve_for != "Minimum detectable effect":
                if method == pc.T_PAIRED:
                    eff_in = st.number_input("Expected mean difference", value=2.0, step=0.5, key=f"{p}_eff_abs")
                elif effect_mode == "Relative (%)":
                    eff_in = st.number_input("Effect, relative % (e.g. 5 = +5%, −3 = −3%)", value=5.0, step=0.5,
                                             key=f"{p}_eff_rel")
                else:
                    unit = "pp" if is_prop else "metric units"
                    eff_in = st.number_input(f"Effect, absolute ({unit}, signed)",
                                             value=0.5 if is_prop else 2.0, step=0.1, key=f"{p}_eff_abs2")
            else:
                eff_in = None
            margin = 0.0
            if test_type == "Non-inferiority":
                unit = "pp" if is_prop else "metric units"
                margin_in = st.number_input(f"Non-inferiority margin ({unit})", 0.0001,
                                            value=0.5 if is_prop else 1.0, step=0.1, key=f"{p}_margin")
                margin = margin_in / 100 if is_prop else margin_in

        with f2:
            st.markdown("**Test settings**")
            alpha = st.number_input("Significance level α", 0.0001, 0.5, 0.05, 0.005, format="%.4f", key=f"{p}_alpha")
            target_power = None
            if solve_for != "Power":
                target_power = st.number_input("Target power (1 − β)", 0.5, 0.999, 0.80, 0.05, format="%.3f",
                                               key=f"{p}_power")
            if one_group:
                k_treat, ratio, bonferroni = 0, 1.0, False
            else:
                k_treat = int(st.number_input("Treatment groups (each compared with control)", 1, 20, 1,
                                              key=f"{p}_k"))
                bonferroni = st.checkbox("Bonferroni-adjust α for multiple treatments", value=True,
                                         key=f"{p}_bonf")
                ratio = st.number_input("Allocation ratio (each treatment ÷ control)", 0.05, 20.0, 1.0, 0.1,
                                        key=f"{p}_ratio",
                                        help="1 = equal groups; 0.5 = each treatment gets half the users of control.")
            rho = st.slider("CUPED: pre-period correlation ρ", 0.0, 0.95, 0.0, 0.05, key=f"{p}_rho",
                            help="Variance shrinks by 1 − ρ². 0 = no CUPED. For proportions this is an approximation.")

        with f3:
            st.markdown("**Traffic**")
            daily = st.number_input("Eligible users per day", 1, value=10_000, step=1_000, key=f"{p}_daily")
            exposure = st.number_input("Share of eligible traffic in the test (%)", 1.0, 100.0, 100.0, 5.0,
                                       key=f"{p}_exposure") / 100
            n_given = days_given = None
            if solve_for != "Sample size":
                if n_source == "Per-group sample size":
                    lbl = "Sample size (pairs / users)" if one_group else "Control group size"
                    n_given = st.number_input(lbl, 2, value=20_000, step=1_000, key=f"{p}_ngiven")
                else:
                    days_given = st.number_input("Test length (days)", 1, 365, 14, key=f"{p}_days")

        st.form_submit_button("Calculate", type="primary", key=f"{p}_calc")

    # --------------------------------------------------------------- compute ----
    comparisons = k_treat if (bonferroni and k_treat > 1) else 1
    alpha_adj = alpha / comparisons
    try:
        design = pc.Design(method, baseline=baseline, sd=sd, alpha=alpha_adj, alternative=alternative,
                           ratio=ratio, margin=margin, var_factor=1 - rho ** 2)
    except ValueError as e:
        st.error(str(e))
        return

    def to_diff(x):
        if method == pc.T_PAIRED:
            return x
        if effect_mode == "Relative (%)":
            return baseline * x / 100
        return x / 100 if is_prop else x

    diff = to_diff(eff_in) if eff_in is not None else None
    if diff is not None and diff == 0 and margin == 0:
        st.error("The effect is 0. Enter a non-zero effect, or solve for the minimum detectable effect.")
        return
    if diff is not None and is_prop and not 0 < baseline + diff < 1:
        st.error("Control rate plus effect falls outside 0–100%. Use a smaller effect.")
        return

    share_c = 1 / (1 + k_treat * ratio) if not one_group else 1.0

    def split_from_total(total_users):
        nc = total_users * share_c
        return nc, (nc * ratio if not one_group else None)

    if solve_for != "Sample size":
        if n_source == "Per-group sample size":
            n_c = float(n_given)
            n_t = None if one_group else math.ceil(n_c * ratio - 1e-9)
        else:
            n_c, n_t = split_from_total(daily * exposure * days_given)
            if n_c < 2:
                st.error("Too few users for this test length. Increase traffic or days.")
                return

    st.divider()
    r1, r2, r3, r4 = st.columns(4)
    notes, plan = [], []

    if solve_for == "Sample size":
        res = pc.solve_n(design, diff, target_power)
        if res is None:
            st.error("This effect can't be detected with the chosen alternative (it points the other way). "
                     "Flip the effect sign or the alternative.")
            return
        total = res.n_control + k_treat * res.n_treatment
        days = pc.days_needed(total, daily, exposure)
        if one_group:
            r1.metric("Sample size" if is_prop else "Pairs / users", fmt_int(res.n_control))
        else:
            r1.metric("Control", fmt_int(res.n_control))
            r2.metric("Each treatment" if k_treat > 1 else "Treatment", fmt_int(res.n_treatment))
        r3.metric("Total users", fmt_int(total))
        r4.metric("Duration", fmt_days(days), help=f"{days / 7:.1f} weeks")
        st.markdown(f"**Effect:** {fmt_effect(is_prop, diff, baseline if method != pc.T_PAIRED else None)}"
                    f" · **achieved power** {res.achieved_power:.3f}")
        cur_nc, cur_diff = res.n_control, diff
        plan += [("Control / sample size", fmt_int(res.n_control)),
                 ("Each treatment", fmt_int(res.n_treatment) if not one_group else "—"),
                 ("Total users", fmt_int(total)), ("Duration (days)", str(days)),
                 ("Achieved power", f"{res.achieved_power:.4f}")]
        if days < 7:
            notes.append("Under a week: run at least 7 full days to cover weekly patterns.")
    elif solve_for == "Power":
        pw = pc.power(design, n_c, diff, n_t)
        total = n_c + (0 if one_group else k_treat * n_t)
        days = pc.days_needed(total, daily, exposure)
        r1.metric("Power", f"{pw:.1%}")
        r2.metric("Control / sample" if not one_group else "Sample size", fmt_int(math.floor(n_c)))
        r3.metric("Total users", fmt_int(total))
        r4.metric("Duration", fmt_days(days) if n_source == "Per-group sample size" else fmt_days(days_given))
        st.markdown(f"**Effect:** {fmt_effect(is_prop, diff, baseline if method != pc.T_PAIRED else None)}")
        if pw < 0.8:
            notes.append("Power below 80%: a real effect of this size would often be missed.")
        cur_nc, cur_diff = n_c, diff
        plan += [("Power", f"{pw:.4f}"), ("Control / sample size", fmt_int(n_c)), ("Total users", fmt_int(total))]
    else:
        mde = pc.solve_mde(design, n_c, target_power, direction, n_t)
        if mde is None:
            st.error("No effect within the valid range reaches the target power with this sample size.")
            return
        total = n_c + (0 if one_group else k_treat * n_t)
        days = pc.days_needed(total, daily, exposure)
        if is_prop:
            r1.metric("MDE (absolute)", f"{mde * 100:+.3f} pp")
            r2.metric("MDE (relative)", f"{mde / baseline:+.2%}")
        else:
            r1.metric("MDE (absolute)", f"{mde:+,.4g}")
            r2.metric("MDE (relative)", f"{mde / baseline:+.2%}" if baseline else "—")
        r3.metric("Total users", fmt_int(total))
        r4.metric("Duration", fmt_days(days) if n_source == "Per-group sample size" else fmt_days(days_given))
        if is_prop:
            st.markdown(f"**Detectable change:** {baseline:.2%} → {baseline + mde:.2%} at {target_power:.0%} power")
        if test_type == "Non-inferiority":
            notes.append("For non-inferiority, the MDE is the smallest true difference that can be shown to be "
                         "above −margin with the target power; it can be negative.")
        cur_nc, cur_diff = n_c, mde
        plan += [("MDE (absolute)", f"{mde:.6g}"), ("Control / sample size", fmt_int(n_c)),
                 ("Total users", fmt_int(total))]

    if comparisons > 1:
        notes.append(f"α per comparison = {alpha_adj:.4g} (Bonferroni over {comparisons} treatments).")
    if rho > 0:
        notes.append(f"CUPED with ρ = {rho:.2f} reduces the required sample by {rho ** 2:.0%}.")
    if not one_group and ratio != 1:
        notes.append(f"Unequal allocation: each treatment gets {ratio:g}× the control group size.")
    for n in notes:
        st.caption("• " + n)

    # ---------------------------------------------------------------- charts ----
    ch1, ch2 = st.columns(2)
    n_grid = np.unique(np.linspace(max(2, cur_nc * 0.1), cur_nc * 2.5, 80).round())
    pw_grid = [pc.power(design, n, cur_diff) for n in n_grid]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=n_grid, y=pw_grid, mode="lines", line=dict(color=BLUE, width=2.5),
                             hovertemplate="n=%{x:,.0f}: %{y:.1%}<extra></extra>"))
    if target_power:
        fig.add_hline(y=target_power, line=dict(color=GREY, dash="dot"))
    fig.add_trace(go.Scatter(x=[cur_nc], y=[pc.power(design, cur_nc, cur_diff, None)], mode="markers",
                             marker=dict(size=11, color=ORANGE), hoverinfo="skip"))
    ch1.plotly_chart(chart_layout(fig, "Power vs. sample size", "Control group size" if not one_group
                                  else "Sample size", "Power", y_pct=True), width="stretch")

    fig2 = go.Figure()
    sign = 1 if cur_diff + margin >= 0 else -1
    base_eff = abs(cur_diff + margin)
    eff_grid = [(-margin + sign * base_eff * f) for f in np.linspace(0.25, 3, 56)]
    if is_prop:
        eff_grid = [e for e in eff_grid if 0 < baseline + e < 1]
    to_x = (lambda e: e * 100) if is_prop else (lambda e: e)
    x_title = "Effect (pp)" if is_prop else "Effect (metric units)"
    if solve_for == "Sample size":
        xs, ys = [], []
        for e in eff_grid:
            r = pc.solve_n(design, e, target_power)
            if r:
                xs.append(to_x(e))
                ys.append(r.n_control + k_treat * r.n_treatment)
        fig2.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color=BLUE, width=2.5),
                                  hovertemplate="%{x:.3g}: %{y:,.0f} users<extra></extra>"))
        fig2.add_trace(go.Scatter(x=[to_x(cur_diff)], y=[total], mode="markers",
                                  marker=dict(size=11, color=ORANGE), hoverinfo="skip"))
        ch2.plotly_chart(chart_layout(fig2, "Total sample size vs. effect", x_title, "Total users (log)",
                                      log_y=True), width="stretch")
    else:
        ys = [pc.power(design, cur_nc, e, n_t) for e in eff_grid]
        fig2.add_trace(go.Scatter(x=[to_x(e) for e in eff_grid], y=ys, mode="lines",
                                  line=dict(color=BLUE, width=2.5),
                                  hovertemplate="%{x:.3g}: %{y:.1%}<extra></extra>"))
        fig2.add_trace(go.Scatter(x=[to_x(cur_diff)], y=[pc.power(design, cur_nc, cur_diff, n_t)],
                                  mode="markers", marker=dict(size=11, color=ORANGE), hoverinfo="skip"))
        if target_power:
            fig2.add_hline(y=target_power, line=dict(color=GREY, dash="dot"))
        ch2.plotly_chart(chart_layout(fig2, "Power vs. effect at this sample size", x_title, "Power",
                                      y_pct=True), width="stretch")

    # ----------------------------------------------------- sensitivity table ----
    if solve_for == "Sample size":
        with st.expander("Sensitivity: total users and days by effect and power", expanded=False):
            rows = []
            for f in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
                e = -margin + sign * base_eff * f
                if is_prop and not 0 < baseline + e < 1:
                    continue
                row = {"Effect": fmt_effect(is_prop, e, baseline if method != pc.T_PAIRED else None)}
                for pw_t in (0.8, 0.9, 0.95):
                    r = pc.solve_n(design, e, pw_t)
                    tot = r.n_control + k_treat * r.n_treatment if r else None
                    row[f"Users @ {pw_t:.0%}"] = f"{tot:,}" if tot else "—"
                    row[f"Days @ {pw_t:.0%}"] = pc.days_needed(tot, daily, exposure) if tot else None
                rows.append(row)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    with st.expander("Method and cross-check"):
        st.markdown(
            f"- **Test:** `{method}` · alternative **{alternative}** · α per comparison **{alpha_adj:.4g}**"
            + (f" · margin **{margin:g}**" if margin else "") + "\n"
            "- Power comes from statsmodels; required n and MDE are found by root-finding on that power "
            "function, then rounded up to whole users (treatment = ⌈ratio × control⌉).\n"
            "- Fixed-horizon design: analyse once at the end. Peeking needs a sequential test (e.g. mSPRT).\n"
            "- Duration = total users ÷ (eligible users per day × share in test), rounded up."
        )
        if solve_for == "Sample size":
            approx = pc.normal_approx_n_control(design, diff, target_power)
            st.markdown(f"Normal-approximation check (unpooled variance): **{approx:,.1f}** "
                        f"{'users' if one_group else 'control users'} vs. solver **{res.n_control:,}**.")

    plan = [("Metric", metric), ("Test", method), ("Hypothesis", test_type), ("Alternative", alternative),
            ("Alpha (per comparison)", f"{alpha_adj:.4g}"), ("Baseline", f"{baseline:g}"),
            ("SD", f"{sd:g}" if sd else "—"), ("Effect (absolute)", f"{cur_diff:.6g}"),
            ("Margin", f"{margin:g}"), ("Treatments", str(k_treat)), ("Allocation ratio", f"{ratio:g}"),
            ("CUPED rho", f"{rho:g}"), ("Daily eligible users", fmt_int(daily)),
            ("Exposure", f"{exposure:.0%}")] + plan
    download_plan(plan, key=f"{p}_dl")


# --------------------------------------------------------- 3+ groups (omnibus) ----
def multi_group_tab():
    p = "mg"
    c1, c2 = st.columns(2)
    metric = c1.radio("Metric", ["Mean — one-way ANOVA (FTestAnovaPower)",
                                 "Proportion — χ² test, 2 × k table (GofChisquarePower)"],
                      key=f"{p}_metric")
    is_prop = metric.startswith("Proportion")
    solve_for = c2.radio("Solve for", ["Sample size", "Power"], key=f"{p}_solve", horizontal=True)
    st.caption("Omnibus test: is there any difference among the k groups? Equal group sizes. "
               "For each-treatment-vs-control comparisons use the Two groups tab with several treatments.")

    with st.form(f"{p}_form"):
        f1, f2, f3 = st.columns(3)
        with f1:
            if is_prop:
                vals = st.text_input("Expected conversion rate per group (%), comma-separated",
                                     "10, 10.5, 11", key=f"{p}_rates")
                sd = None
            else:
                vals = st.text_input("Expected mean per group, comma-separated", "50, 52, 53", key=f"{p}_means")
                sd = st.number_input("Common standard deviation", 0.0001, value=20.0, step=1.0, key=f"{p}_sd")
        with f2:
            alpha = st.number_input("Significance level α", 0.0001, 0.5, 0.05, 0.005, format="%.4f", key=f"{p}_alpha")
            target_power = st.number_input("Target power", 0.5, 0.999, 0.8, 0.05, format="%.3f", key=f"{p}_power") \
                if solve_for == "Sample size" else None
            n_per_group = st.number_input("Users per group", 2, value=5_000, step=500, key=f"{p}_n") \
                if solve_for == "Power" else None
        with f3:
            daily = st.number_input("Eligible users per day", 1, value=10_000, step=1_000, key=f"{p}_daily")
            exposure = st.number_input("Share of traffic in test (%)", 1.0, 100.0, 100.0, 5.0, key=f"{p}_exp") / 100
        st.form_submit_button("Calculate", type="primary", key=f"{p}_calc")

    try:
        xs = [float(v) for v in vals.replace(";", ",").split(",") if v.strip()]
    except ValueError:
        st.error("Enter numbers separated by commas.")
        return
    k = len(xs)
    if k < 2:
        st.error("Enter at least two groups.")
        return
    if is_prop:
        if not all(0 < x < 100 for x in xs):
            st.error("Rates must be between 0 and 100%.")
            return
        es = pc.cohens_w_rates([x / 100 for x in xs])
        es_name, solver = "Cohen's w", pc.chisq_solve
    else:
        es = pc.cohens_f(xs, sd)
        es_name, solver = "Cohen's f", pc.anova_solve
    if es == 0:
        st.error("All groups are equal, so there is no effect to detect.")
        return

    st.divider()
    r1, r2, r3, r4 = st.columns(4)
    r1.metric(es_name, f"{es:.4f}")
    if solve_for == "Sample size":
        n_total_raw = solver(k, alpha, es, None, target_power)
        per = math.ceil(n_total_raw / k - 1e-9)
        total = per * k
        achieved = solver(k, alpha, es, total, None)
        days = pc.days_needed(total, daily, exposure)
        r2.metric("Per group", fmt_int(per))
        r3.metric("Total users", fmt_int(total))
        r4.metric("Duration", fmt_days(days), help=f"{days / 7:.1f} weeks")
        st.markdown(f"**{k} groups** · achieved power {achieved:.3f}")
    else:
        total = int(n_per_group) * k
        pw = solver(k, alpha, es, total, None)
        r2.metric("Power", f"{pw:.1%}")
        r3.metric("Total users", fmt_int(total))
        r4.metric("Duration", fmt_days(pc.days_needed(total, daily, exposure)))

    grid = np.linspace(max(2 * k, total * 0.1), total * 2.5, 80)
    fig = go.Figure(go.Scatter(x=grid / k, y=[solver(k, alpha, es, n, None) for n in grid], mode="lines",
                               line=dict(color=BLUE, width=2.5), hovertemplate="%{x:,.0f}/group: %{y:.1%}<extra></extra>"))
    if target_power:
        fig.add_hline(y=target_power, line=dict(color=GREY, dash="dot"))
    fig.add_trace(go.Scatter(x=[total / k], y=[solver(k, alpha, es, total, None)], mode="markers",
                             marker=dict(size=11, color=ORANGE), hoverinfo="skip"))
    st.plotly_chart(chart_layout(fig, "Power vs. users per group", "Users per group", "Power", y_pct=True),
                    width="stretch")


# --------------------------------------------------------------------- page ----
st.title("Experiment sample size & power calculator")
st.caption("Proportions and means · one- or two-sided · unequal allocation · non-inferiority · "
           "CUPED · solve for sample size, power or MDE. Power calculations use statsmodels.")

tab1, tab2, tab3, tab4 = st.tabs(["Two groups (A/B, A/B/n)", "One group (paired / vs. benchmark)",
                                  "3+ groups (ANOVA / χ²)", "Methods"])
with tab1:
    design_tab("ab", one_group=False)
with tab2:
    design_tab("one", one_group=True)
with tab3:
    multi_group_tab()
with tab4:
    st.markdown("""
| Design | Metric | statsmodels | Effect size |
|---|---|---|---|
| Two groups | Proportion | `power_proportions_2indep` (z-test) | difference in proportions |
| Two groups | Proportion | `NormalIndPower` + `proportion_effectsize` | Cohen's h (arcsine) |
| Two groups | Mean | `TTestIndPower` / `NormalIndPower` | Cohen's d = Δ / SD |
| One group | Proportion vs. benchmark | `NormalIndPower(ratio=0)` | Cohen's h |
| One group | Paired / one-sample mean | `TTestPower` | d = mean difference / SD of differences |
| 3+ groups | Mean | `FTestAnovaPower` | Cohen's f |
| 3+ groups | Proportion | `GofChisquarePower` (df = k − 1) | Cohen's w |

**Alternatives.** Two-sided tests any difference. One-sided *larger* tests treatment > control;
*smaller* tests treatment < control. One-sided tests need fewer users but cannot detect an effect in the
other direction.

**Allocation.** Ratio = each treatment's size ÷ control's size. With several treatments, the total is
control + k × treatment and α can be Bonferroni-adjusted.

**Non-inferiority.** H0: treatment − control ≤ −margin. For proportions statsmodels only supports
equality testing, so the app uses a Wald z-test with unpooled variance (statsmodels `normal_power_het`).

**CUPED.** A pre-period covariate with correlation ρ cuts variance by 1 − ρ², so the app treats n users
as n ÷ (1 − ρ²) effective users.

**Solving.** Power is monotone in n and in the effect, so sample size and MDE are found by root-finding on
the statsmodels power function, then rounded up to whole users.
""")
