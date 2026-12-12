"""Experiment Power Studio — a one-screen visual story for planning A/B tests (Databricks App).

Inputs live in the left nav; the main area tells the story of the test:
headline verdict -> assumptions -> key numbers -> three chapters
(signal vs. noise, evidence over time, the price of precision).
All power numbers come from statsmodels via power_core.
"""

from __future__ import annotations

import io
import math
from statistics import NormalDist

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import power_core as pc

st.set_page_config(page_title="Experiment Power Studio", page_icon="🧪", layout="wide",
                   initial_sidebar_state="expanded")

# warm editorial palette: ivory, ink, clay accent, sky / olive / kraft supporting tones
CLAY, CLAY_D, SKY, FIG, KRAFT, OLIVE = "#D97757", "#B85C3E", "#6A9BCC", "#BF4D43", "#D4A27F", "#788C5D"
INK, MUTED, GRID, REF = "#141413", "#73726C", "#EDEBE3", "#B0AEA5"
INDIGO, VIOLET, TEAL = CLAY, INK, SKY  # roles: main series, plan marker, secondary series
Z = NormalDist().inv_cdf
CHART_H = 262
PLOTLY_CFG = {"displayModeBar": False}

# ======================================================================= CSS ====
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,400;8..60,500;8..60,600&display=swap');
:root {
  --ivory: #FAF9F5; --ivory-2: #F0EEE6; --line: #E6E3D8; --line-2: #DAD7CB;
  --ink: #141413; --ink-2: #3D3D3A; --muted: #73726C; --cloud: #B0AEA5;
  --clay: #D97757; --clay-d: #B85C3E; --kraft: #D4A27F; --manilla: #EBDBBC;
  --olive: #788C5D; --sky: #6A9BCC; --fig: #BF4D43;
  --serif: "Source Serif 4", "Iowan Old Style", Georgia, serif;
}
.block-container {padding: 1.7rem 1.8rem 0.4rem 1.8rem !important; max-width: 100% !important;}
[data-testid="stToolbarActions"], #MainMenu, footer {visibility: hidden;}
header[data-testid="stHeader"] {background: transparent; height: 2.2rem;}
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"] {gap: 0.7rem;}

/* ---------- sidebar ---------- */
section[data-testid="stSidebar"] {width: 352px !important; min-width: 352px !important; border-right: 1px solid var(--line);}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {padding-top: 0.2rem;}
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap: 0.45rem;}
section[data-testid="stSidebar"] label p, section[data-testid="stSidebar"] label {font-size: 12.5px !important; color: var(--ink-2);}
section[data-testid="stSidebar"] [data-testid="stNumberInputStepDown"],
section[data-testid="stSidebar"] [data-testid="stNumberInputStepUp"] {display: none;}
[data-testid="stSidebarHeader"] {height: 2.3rem; padding-top: .45rem; padding-bottom: 0; margin-bottom: 0;}
.brand {display:flex; align-items:center; gap:11px; padding: 2px 2px 12px 2px;}
.brand .logo {width:34px; height:34px; border-radius:9px; display:grid; place-items:center; background: var(--ink);}
.brand .logo svg {width:20px; height:20px}
.brand .name {font-family: var(--serif); font-weight:600; font-size:18px; color:var(--ink); letter-spacing:-.01em; line-height:1.05}
.brand .tag {font-size:11px; color:var(--muted); margin-top:2px}
.side-h {font-size:10.5px; font-weight:600; letter-spacing:.14em; text-transform:uppercase; color:var(--muted);
  margin: 12px 0 2px 2px; padding-top: 10px; border-top: 1px solid var(--line);}
.st-key-nav, .st-key-nav .stRadio, .st-key-nav [role="radiogroup"], .st-key-nav [role="radiogroup"] > div {width: 100% !important;}
.st-key-nav [role="radiogroup"] {gap: 2px;}
.st-key-nav [data-testid="stRadioOption"] {padding: 6px 12px; border-radius: 9px; width: 100%; margin: 0;
  transition: background .15s; cursor: pointer; border: 1px solid transparent;}
.st-key-nav [data-testid="stRadioOption"]:hover {background: #E9E6DC;}
.st-key-nav [data-testid="stRadioOption"][data-selected="true"] {background: var(--ivory); border-color: var(--line-2);
  box-shadow: inset 3px 0 0 var(--clay);}
.st-key-nav [data-testid="stRadioOption"] > div > div:first-child {display: none;}
.st-key-nav [data-testid="stRadioOption"] p {font-size: 13.5px !important; font-weight: 500; color: var(--ink-2);}
.st-key-nav [data-testid="stRadioOption"][data-selected="true"] p {color: var(--ink); font-weight: 600;}
.st-key-nav [data-testid="stRadioOption"] p span[role="img"] {margin-right: 8px; color: var(--clay); font-size: 18px;}
section[data-testid="stSidebar"] input {height: 34px; padding-top: 4px; padding-bottom: 4px;}
section[data-testid="stSidebar"] [data-testid="stNumberInputContainer"], section[data-testid="stSidebar"] [data-baseweb="input"] {min-height: 34px; height: 34px;}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button {min-height: 32px; padding: 3px 12px;}
section[data-testid="stSidebar"] [data-testid="stExpander"] summary {padding-top: 6px; padding-bottom: 6px;}
section[data-testid="stSidebar"] .stFormSubmitButton button {width: 100%; background: var(--ink); border: 0;
  color: var(--ivory); font-weight: 600; letter-spacing: .01em;}
section[data-testid="stSidebar"] .stFormSubmitButton button:hover {background: var(--clay); color: #fff;}

/* ---------- story ---------- */
.hero {background: var(--ivory-2); border: 1px solid var(--line); border-radius: 16px;
  padding: 16px 22px 14px 22px; position: relative; margin-bottom: 4px;}
.eyebrow {font-size: 11px; letter-spacing: .16em; text-transform: uppercase; color: var(--clay-d); font-weight: 600;}
.headline {font-family: var(--serif); font-size: 23px; line-height: 1.36; font-weight: 400; color: var(--ink);
  margin-top: 4px; letter-spacing: -.005em;}
.headline b {font-weight: 600; color: var(--ink); background: linear-gradient(transparent 62%, rgba(217,119,87,.28) 62%);
  padding: 0 1px;}
.verdict {display:inline-flex; align-items:center; gap:8px; margin-top: 9px; padding: 4px 12px 4px 9px;
  border-radius: 999px; font-size: 12.5px; font-weight: 600;}
.verdict .dot {width:8px; height:8px; border-radius:50%;}
.verdict.good {background:#E8ECDF; color:#4A5A36; border:1px solid #CFD8C0} .verdict.good .dot{background:var(--olive)}
.verdict.warn {background:#F4E8D8; color:#8A5A2B; border:1px solid #E6CFAE} .verdict.warn .dot{background:var(--kraft)}
.verdict.bad  {background:#F5E0DA; color:#9A3B2D; border:1px solid #EBC3B8} .verdict.bad .dot{background:var(--fig)}
.verdict.info {background:#E3ECF5; color:#35597F; border:1px solid #C8D9EA} .verdict.info .dot{background:var(--sky)}
.verdict .tip {font-weight:400; color:var(--muted); margin-left:4px}
.ribbon {display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin: 2px 0 6px 0;}
.ribbon .lead {font-size:10.5px; font-weight:600; letter-spacing:.14em; text-transform:uppercase; color:var(--cloud); margin-right:4px}
.chip {display:inline-flex; gap:6px; align-items:center; padding:4px 10px; border-radius:999px; background:#FFFFFF;
  border:1px solid var(--line); font-size:12.5px; color:var(--ink-2); white-space:nowrap}
.chip i {font-style:normal; color:var(--muted)}
.arrow {color:var(--line-2); font-size:13px}
.kpis {display:grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 8px;}
.kpi {background:#FFFFFF; border:1px solid var(--line); border-radius:14px; padding: 11px 16px 10px 16px; position: relative; overflow: hidden;}
.kpi .label {font-size:10.5px; color:var(--muted); font-weight:600; text-transform:uppercase; letter-spacing:.12em}
.kpi .value {font-family: var(--serif); font-size:31px; font-weight:500; color:var(--ink); line-height:1.12;
  letter-spacing:-.015em; font-variant-numeric: tabular-nums lining-nums}
.kpi .sub {font-size:12px; color:var(--muted); margin-top:1px}
.kpi .bar {display:none}
.kpi.hl {background: var(--ink); border-color: var(--ink);}
.kpi.hl .label {color: var(--cloud)} .kpi.hl .sub {color: #C9C6BC} .kpi.hl .value {color: var(--ivory)}
.kpi.hl > div {position: relative; z-index: 1}
.kpi.hl::after {content:""; position:absolute; z-index: 0; right:-16px; top:-16px; width:58px; height:58px; border-radius:50%;
  background: var(--clay); opacity:.9}
.ch-head {display:flex; gap:10px; align-items:flex-start; margin-bottom: 2px}
.ch-num {flex: none; width:24px; height:24px; border-radius:50%; display:grid; place-items:center;
  font-family: var(--serif); font-weight:600; font-size:13px; color:var(--ivory); background:var(--clay)}
.ch-title {font-family: var(--serif); font-weight:600; font-size:16px; color:var(--ink); line-height:1.2}
.ch-ins {font-size:12.3px; color:var(--muted); line-height:1.4; margin-top:2px; min-height: 33px}
.ch-ins b {color:var(--ink-2)}
[class*="st-key-card"] {background:#FFFFFF; border:1px solid var(--line) !important; border-radius:16px !important;
  padding: 12px 14px 4px 14px !important;}
.errcard {background:#F5E0DA; border:1px solid #EBC3B8; color:#7E2F23; border-radius:14px; padding:12px 16px; font-weight:500}
.mcard {background:#FFFFFF; border:1px solid var(--line); border-radius:14px; padding:14px 16px; height:100%}
.mcard h4 {margin:0 0 4px 0; font-family: var(--serif); font-weight:600; font-size:16px; color:var(--ink)}
.mcard p {margin:0; font-size:12.8px; color:var(--ink-2); line-height:1.5}
.mcard code {font-size:11.5px; background:var(--ivory-2); color:var(--clay-d); padding:1px 5px; border-radius:5px}
.mgrid {display:grid; grid-template-columns: repeat(3,1fr); gap: 12px; margin-top: 8px}
.toolbar-note {font-size:11.5px; color:var(--cloud); text-align:right; padding-top:6px}
@media (max-height: 820px), (max-width: 1360px) {
  .block-container {padding-top: 1.2rem !important;}
  .hero {padding: 11px 18px;} .headline {font-size: 19px; line-height: 1.33;} .verdict {margin-top: 5px;}
  .kpi {padding: 8px 14px 7px 14px;} .kpi .value {font-size: 25px;} .ch-ins {min-height: 0; font-size: 11.8px;}
  .chip {font-size: 12px; padding: 3px 9px;}
}
</style>
""", unsafe_allow_html=True)


# =================================================================== helpers ====
def html(s: str):
    st.markdown(s, unsafe_allow_html=True)


def fmt_int(x) -> str:
    return f"{int(round(x)):,}"


def fmt_days(n: int) -> str:
    return f"{n:,} day" + ("" if n == 1 else "s")


def fmt_users(x) -> str:
    x = float(x)
    if x >= 1e6:
        return f"{x / 1e6:.2f}M"
    if x >= 1e4:
        return f"{x / 1e3:.0f}k"
    return fmt_int(x)


def kpi_html(items) -> str:
    cells = []
    for i, (label, value, sub) in enumerate(items):
        cls = "kpi hl" if i == 0 else "kpi"
        cells.append(f'<div class="{cls}" data-kpi="{label}"><div class="bar"></div><div class="label">{label}</div>'
                     f'<div class="value">{value}</div><div class="sub">{sub}</div></div>')
    return f'<div class="kpis">{"".join(cells)}</div>'


def chapter(num: int, title: str, insight: str):
    html(f'<div class="ch-head"><div class="ch-num">{num}</div><div><div class="ch-title">{title}</div>'
         f'<div class="ch-ins">{insight}</div></div></div>')


def verdict_html(kind: str, text: str, tip: str = "") -> str:
    tip_html = f'<span class="tip">· {tip}</span>' if tip else ""
    return f'<span class="verdict {kind}"><span class="dot"></span>{text}{tip_html}</span>'


def base_fig(height=CHART_H) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        height=height, margin=dict(l=4, r=8, t=6, b=4), showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", size=11, color=MUTED), hovermode="x unified",
        hoverlabel=dict(bgcolor="#FAF9F5", font_size=12, bordercolor="#DAD7CB"),
    )
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor="#DAD7CB", ticks="outside", tickcolor="#DAD7CB",
                     title_font=dict(size=11))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, title_font=dict(size=11))
    return fig


def show(fig, key):
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CFG, key=key)


def err(msg: str):
    html(f'<div class="errcard">⚠ {msg}</div>')


def seg(label, options, default, key, **kw):
    v = st.segmented_control(label, options, default=default, key=key, **kw)
    return v if v is not None else default


# ================================================================ cached math ===
@st.cache_data(show_spinner=False, max_entries=256)
def c_solve_n(d: pc.Design, diff: float, target: float):
    return pc.solve_n(d, diff, target)


@st.cache_data(show_spinner=False, max_entries=256)
def c_solve_mde(d: pc.Design, n_c: float, target: float, direction: int, n_t):
    return pc.solve_mde(d, n_c, target, direction, n_t)


def sampling_se(d: pc.Design, n_c: float, n_t: float | None, diff: float) -> float:
    """Normal-approximation standard error of the observed difference (for the picture only)."""
    if d.method in pc.PROPORTION_METHODS:
        pc_, pt = d.baseline, d.baseline + diff
        if d.one_group:
            return math.sqrt(pc_ * (1 - pc_) / n_c * d.var_factor)
        return math.sqrt((pc_ * (1 - pc_) / n_c + pt * (1 - pt) / n_t) * d.var_factor)
    if d.one_group:
        return d.sd / math.sqrt(n_c) * math.sqrt(d.var_factor)
    return d.sd * math.sqrt((1 / n_c + 1 / n_t) * d.var_factor)


# ============================================================== left nav ========
VIEWS = {
    "ab": ":material/compare_arrows: A/B · A/B/n test",
    "one": ":material/adjust: Paired · vs. benchmark",
    "multi": ":material/stacked_bar_chart: Multi-group (ANOVA · χ²)",
    "methods": ":material/menu_book: Methods",
}

with st.sidebar:
    html('<div class="brand"><div class="logo"><svg viewBox="0 0 20 20"><rect x="2" y="11" width="4" height="7" rx="1" '
         'fill="#B0AEA5"/><rect x="8" y="6" width="4" height="12" rx="1" fill="#FAF9F5"/><rect x="14" y="2" width="4" '
         'height="16" rx="1" fill="#D97757"/></svg></div><div><div class="name">Experiment Power Studio</div>'
         '<div class="tag">Plan tests that can actually find the answer</div></div></div>')
    view = st.radio("Navigate", list(VIEWS), format_func=VIEWS.get, key="nav", label_visibility="collapsed")


# ===================================================== two-group / one-group ====
def design_inputs(p: str, one_group: bool) -> dict:
    """Left-nav controls. Selectors apply instantly; numbers apply on Calculate / Enter."""
    with st.sidebar:
        html('<div class="side-h">The question</div>')
        solve_for = seg("Solve for", ["Sample size", "Power", "MDE"], "Sample size", f"{p}_solve",
                        help="MDE = minimum detectable effect")
        if one_group:
            metric = seg("Metric", ["Rate vs. benchmark", "Paired mean"], "Rate vs. benchmark", f"{p}_metric",
                         label_visibility="collapsed")
            is_prop = metric.startswith("Rate")
            method = pc.ONE_PROP if is_prop else pc.T_PAIRED
            test_type = "Standard"
        else:
            metric = seg("Metric", ["Conversion rate", "Average (mean)"], "Conversion rate", f"{p}_metric",
                         label_visibility="collapsed")
            is_prop = metric == "Conversion rate"
            with st.expander("Test & hypothesis", expanded=False):
                if is_prop:
                    m = st.selectbox("Statistical test", ["Two-proportion z-test", "Arcsine (Cohen's h) z-test"],
                                     key=f"{p}_method_p")
                    method = pc.WALD if m.startswith("Two-proportion") else pc.COHEN_H
                else:
                    m = st.selectbox("Statistical test", ["Two-sample t-test", "Two-sample z-test"],
                                     key=f"{p}_method_m")
                    method = pc.T_IND if m.endswith("t-test") else pc.Z_IND
                types = ["Superiority", "Non-inferiority"] if method != pc.COHEN_H else ["Superiority"]
                test_type = seg("Hypothesis", types, "Superiority", f"{p}_ttype_{method}",
                                help="Non-inferiority: show treatment is not worse than control by more than a margin.")
        if test_type == "Non-inferiority":
            alternative = "larger"
            st.caption("Non-inferiority tests are one-sided: treatment > control − margin.")
        else:
            alt_lbl = seg("Alternative", ["≠ Two-sided", "> Greater", "< Less"], "≠ Two-sided", f"{p}_alt",
                          help="Two-sided: any difference. Greater/Less: one direction only (fewer users needed).")
            alternative = {"≠ Two-sided": "two-sided", "> Greater": "larger", "< Less": "smaller"}[alt_lbl]
        effect_mode = "Absolute"
        if method != pc.T_PAIRED:
            effect_mode = seg("Effect as", ["Relative %", "Absolute"], "Relative %", f"{p}_emode",
                              label_visibility="collapsed")
        n_source, direction = "Users per group", 1
        if solve_for != "Sample size":
            n_source = seg("Sample from", ["Users per group", "Traffic × days"], "Users per group", f"{p}_nsrc")
        if solve_for == "MDE" and alternative == "two-sided" and test_type != "Non-inferiority":
            direction = 1 if seg("Direction", ["Lift", "Drop"], "Lift", f"{p}_dir") == "Lift" else -1

        html('<div class="side-h">The numbers</div>')
        with st.form(f"{p}_form", border=False):
            c1, c2 = st.columns(2)
            sd, eff_in, margin = None, None, 0.0
            if is_prop:
                baseline = c1.number_input("Benchmark rate %" if one_group else "Control rate %", 0.01, 99.99,
                                           10.0, 0.1, key=f"{p}_base_p") / 100
            elif method == pc.T_PAIRED:
                baseline = 0.0
                sd = c1.number_input("SD of differences", 0.0001, value=10.0, step=1.0, key=f"{p}_sd")
            else:
                baseline = c1.number_input("Control mean", value=50.0, step=1.0, key=f"{p}_base_m")
            if solve_for != "MDE":
                if method == pc.T_PAIRED:
                    eff_in = c2.number_input("Mean difference", value=2.0, step=0.5, key=f"{p}_eff_abs")
                elif effect_mode == "Relative %":
                    eff_in = c2.number_input("Expected change %", value=5.0, step=0.5,
                                             key=f"{p}_eff_rel_{'p' if is_prop else 'm'}",
                                             help="Relative change vs. control, e.g. 5 = +5%, −3 = −3%.")
                else:
                    eff_in = c2.number_input("Change (pp)" if is_prop else "Change (units)",
                                             value=0.5 if is_prop else 2.0, step=0.1,
                                             key=f"{p}_eff_abs_{'p' if is_prop else 'm'}")
            if not is_prop and method != pc.T_PAIRED:
                c3, c4 = st.columns(2)
                sd = c3.number_input("Std. deviation", 0.0001, value=20.0, step=1.0, key=f"{p}_sd")
                if test_type == "Non-inferiority":
                    margin = c4.number_input("NI margin (units)", 0.0001, value=1.0, step=0.1, key=f"{p}_margin")
            elif test_type == "Non-inferiority":
                margin = st.number_input("NI margin (pp)", 0.0001, value=0.5, step=0.1, key=f"{p}_margin") / 100

            c5, c6 = st.columns(2)
            alpha = c5.number_input("Significance α", 0.0001, 0.5, 0.05, 0.005, format="%.3f", key=f"{p}_alpha")
            target_power = None
            if solve_for != "Power":
                target_power = c6.number_input("Target power", 0.5, 0.999, 0.80, 0.05, format="%.2f",
                                               key=f"{p}_power")
            c7, c8 = st.columns(2)
            daily = c7.number_input("Users / day", 1, value=10_000, step=1_000, key=f"{p}_daily")
            n_given = days_given = None
            if solve_for != "Sample size":
                if n_source == "Users per group":
                    n_given = c8.number_input("Users / group" if not one_group else "Sample size", 2,
                                              value=20_000, step=1_000, key=f"{p}_ngiven")
                else:
                    days_given = c8.number_input("Test length (days)", 1, 365, 14, key=f"{p}_days")
            with st.expander("More options", expanded=False):
                d1, d2 = st.columns(2)
                exposure = d1.number_input("Traffic in test %", 1.0, 100.0, 100.0, 5.0, key=f"{p}_exposure") / 100
                if one_group:
                    k_treat, ratio, bonferroni = 0, 1.0, False
                else:
                    k_treat = int(d2.number_input("Treatments", 1, 20, 1, key=f"{p}_k"))
                    ratio = st.number_input("Allocation ratio (treatment ÷ control)", 0.05, 20.0, 1.0, 0.1,
                                            key=f"{p}_ratio")
                    bonferroni = st.checkbox("Bonferroni-adjust α across treatments", True, key=f"{p}_bonf")
                rho = st.slider("CUPED correlation ρ", 0.0, 0.95, 0.0, 0.05, key=f"{p}_rho",
                                help="Variance shrinks by 1 − ρ². 0 = no CUPED.")
            st.form_submit_button("Calculate", type="primary", key=f"{p}_calc")

    return dict(p=p, one_group=one_group, solve_for=solve_for, is_prop=is_prop, method=method,
                test_type=test_type, alternative=alternative, effect_mode=effect_mode, n_source=n_source,
                direction=direction, baseline=baseline, sd=sd, eff_in=eff_in, margin=margin, alpha=alpha,
                target_power=target_power, daily=daily, exposure=exposure, n_given=n_given,
                days_given=days_given, k_treat=k_treat, ratio=ratio, bonferroni=bonferroni, rho=rho)


def compute(c: dict) -> dict:
    comparisons = c["k_treat"] if (c["bonferroni"] and c["k_treat"] > 1) else 1
    alpha_adj = c["alpha"] / comparisons
    out = dict(alpha_adj=alpha_adj, comparisons=comparisons, error=None)
    try:
        d = pc.Design(c["method"], baseline=c["baseline"], sd=c["sd"], alpha=alpha_adj,
                      alternative=c["alternative"], ratio=c["ratio"], margin=c["margin"], var_factor=1 - c["rho"] ** 2)
    except ValueError as e:
        out["error"] = str(e)
        return out
    out["design"] = d

    def to_diff(x):
        if c["method"] == pc.T_PAIRED:
            return x
        if c["effect_mode"] == "Relative %":
            return c["baseline"] * x / 100
        return x / 100 if c["is_prop"] else x

    diff = to_diff(c["eff_in"]) if c["eff_in"] is not None else None
    if diff is not None and diff == 0 and c["margin"] == 0:
        out["error"] = "The expected change is 0. Enter a non-zero effect, or solve for the MDE."
        return out
    if diff is not None and c["is_prop"] and not 0 < c["baseline"] + diff < 1:
        out["error"] = "Control rate plus the change falls outside 0–100%. Use a smaller change."
        return out

    share_c = 1.0 if c["one_group"] else 1 / (1 + c["k_treat"] * c["ratio"])
    out["share_c"] = share_c
    rate = c["daily"] * c["exposure"]
    out["rate"] = rate

    if c["solve_for"] == "Sample size":
        res = c_solve_n(d, diff, c["target_power"])
        if res is None:
            out["error"] = ("This change points the other way from your one-sided alternative, so it can never be "
                            "significant. Flip the sign of the change or the alternative.")
            return out
        n_c, n_t = res.n_control, (None if c["one_group"] else res.n_treatment)
        power = res.achieved_power
    else:
        if c["n_source"] == "Users per group":
            n_c = float(c["n_given"])
            n_t = None if c["one_group"] else math.ceil(n_c * c["ratio"] - 1e-9)
        else:
            n_c = rate * c["days_given"] * share_c
            n_t = None if c["one_group"] else n_c * c["ratio"]
            if n_c < 2:
                out["error"] = "Too few users for this test length. Increase traffic or days."
                return out
        if c["solve_for"] == "Power":
            power = pc.power(d, n_c, diff, n_t)
        else:
            mde = c_solve_mde(d, n_c, c["target_power"], c["direction"], n_t)
            if mde is None:
                out["error"] = "No change within the valid range reaches the target power with this sample."
                return out
            diff = mde
            power = c["target_power"]

    total = n_c + (0 if c["one_group"] else c["k_treat"] * n_t)
    days = (c["days_given"] if c["n_source"] == "Traffic × days" and c["solve_for"] != "Sample size"
            else pc.days_needed(math.ceil(total), c["daily"], c["exposure"]))
    out.update(diff=diff, n_c=n_c, n_t=n_t, total=total, days=days, power=power)
    return out


def describe_change(c, diff) -> str:
    if c["method"] == pc.T_PAIRED:
        return f"a mean difference of <b>{diff:+,.3g}</b>"
    word = "lift" if diff >= 0 else "drop"
    if c["is_prop"]:
        return (f"a <b>{diff / c['baseline']:+.1%} {word}</b> "
                f"({c['baseline']:.2%} → {c['baseline'] + diff:.2%})")
    if c["baseline"]:
        return f"a <b>{diff / c['baseline']:+.1%} {word}</b> ({c['baseline']:,.4g} → {c['baseline'] + diff:,.4g})"
    return f"a change of <b>{diff:+,.4g}</b>"


def change_short(c, diff) -> str:
    if c["method"] == pc.T_PAIRED or not c["baseline"]:
        return f"{diff:+,.4g}"
    if c["is_prop"]:
        return f"{diff / c['baseline']:+.1%} ({c['baseline']:.2%} → {c['baseline'] + diff:.2%})"
    return f"{diff / c['baseline']:+.1%} ({c['baseline']:,.4g} → {c['baseline'] + diff:,.4g})"


def story_header(c, o):
    subject = ("conversion" if c["is_prop"] else "the average") if not c["one_group"] else \
              ("the rate" if c["is_prop"] else "the paired difference")
    alt_word = {"two-sided": "two-sided", "larger": "one-sided (greater)", "smaller": "one-sided (less)"}[c["alternative"]]
    ni = c["test_type"] == "Non-inferiority"
    change = describe_change(c, o["diff"])
    eyebrow = {"ab": "A/B test plan", "one": "Single-group test plan"}[c["p"]]
    if ni:
        eyebrow += " · non-inferiority"

    if c["solve_for"] == "Sample size":
        who = f"<b>{fmt_int(o['total'])} users</b>" + (
            "" if c["one_group"] else f" — {fmt_int(o['n_c'])} in control and {fmt_int(o['n_t'])} per treatment")
        if ni:
            m = c["margin"] * 100 if c["is_prop"] else c["margin"]
            unit = " pp" if c["is_prop"] else ""
            lead = (f"To show the treatment is no worse than control by more than <b>{m:g}{unit}</b> "
                    f"when the true difference is {change}, ")
        else:
            lead = f"To detect {change} in {subject} with <b>{c['target_power']:.0%} power</b>, "
        text = (lead + f"you need {who}. At {fmt_users(o['rate'])} eligible users a day that is "
                f"<b>{fmt_days(o['days'])}</b>.")
        d = o["days"]
        if d <= 14:
            v = verdict_html("good", "Ready to run", "fits in two weeks")
        elif d <= 42:
            v = verdict_html("warn", "Long but feasible", "plan for novelty effects and seasonality")
        else:
            v = verdict_html("bad", "Rethink the design", "raise the MDE, add CUPED, or increase traffic")
    elif c["solve_for"] == "Power":
        n_txt = (f"{fmt_int(o['n_c'])} users" if c["one_group"] else f"{fmt_int(o['n_c'])} users per group")
        text = (f"With {n_txt} ({fmt_days(o['days'])}), you have a <b>{o['power']:.0%} chance</b> of a significant "
                f"result if the true effect is {change} ({alt_word}, α = {c['alpha']:g}).")
        pw = o["power"]
        v = (verdict_html("good", "Well powered") if pw >= 0.8 else
             verdict_html("warn", "Under-powered", "a real effect would often be missed") if pw >= 0.5 else
             verdict_html("bad", "Likely to miss real effects", "run longer or target a bigger change"))
    else:
        text = (f"In <b>{fmt_days(o['days'])}</b> ({fmt_int(o['total'])} users), the smallest change you can "
                f"reliably detect is {change} at <b>{c['target_power']:.0%} power</b>.")
        rel = abs(o["diff"] / c["baseline"]) if c["baseline"] and c["method"] != pc.T_PAIRED else None
        if rel is None:
            v = verdict_html("info", "Sensitivity of this test")
        elif rel <= 0.05:
            v = verdict_html("good", "Sensitive test", "small changes are detectable")
        elif rel <= 0.15:
            v = verdict_html("warn", "Moderate sensitivity", "only medium-sized changes are detectable")
        else:
            v = verdict_html("bad", "Only large changes are detectable", "consider a longer test or CUPED")
    return eyebrow, text, v


def ribbon_html(c, o) -> str:
    chips = []
    if c["is_prop"]:
        chips.append(f'<span class="chip"><i>{"Benchmark" if c["one_group"] else "Baseline"}</i>{c["baseline"]:.2%}</span>')
    elif c["method"] != pc.T_PAIRED:
        chips.append(f'<span class="chip"><i>Baseline</i>{c["baseline"]:,.4g}</span>')
        chips.append(f'<span class="chip"><i>SD</i>{c["sd"]:,.4g}</span>')
    else:
        chips.append(f'<span class="chip"><i>SD of diffs</i>{c["sd"]:,.4g}</span>')
    if c["solve_for"] != "MDE":
        chips.append(f'<span class="chip"><i>Change</i>{change_short(c, o["diff"])}</span>')
    if c["margin"]:
        m = c["margin"] * 100 if c["is_prop"] else c["margin"]
        chips.append(f'<span class="chip"><i>NI margin</i>{m:g}{" pp" if c["is_prop"] else ""}</span>')
    alt = {"two-sided": "≠ two-sided", "larger": "> one-sided", "smaller": "< one-sided"}[c["alternative"]]
    a_txt = f'{c["alpha"]:g}' + (f' ÷ {o["comparisons"]}' if o["comparisons"] > 1 else "")
    chips.append(f'<span class="chip"><i>α</i>{a_txt} · {alt}</span>')
    if c["target_power"]:
        chips.append(f'<span class="chip"><i>Power</i>{c["target_power"]:.0%}</span>')
    if not c["one_group"]:
        split = f'1 : {c["ratio"]:g}' + (f' × {c["k_treat"]}' if c["k_treat"] > 1 else "")
        chips.append(f'<span class="chip"><i>Split</i>{split}</span>')
    chips.append(f'<span class="chip"><i>Traffic</i>{fmt_users(c["daily"])}/day'
                 + (f' · {c["exposure"]:.0%}' if c["exposure"] < 1 else "") + "</span>")
    if c["rho"]:
        chips.append(f'<span class="chip"><i>CUPED ρ</i>{c["rho"]:.2f}</span>')
    return '<div class="ribbon"><span class="lead">Assumptions</span>' + '<span class="arrow">›</span>'.join(chips) + "</div>"


def kpis_for(c, o):
    if c["solve_for"] == "Sample size":
        first = ("Users needed", fmt_int(o["total"]), f"achieved power {o['power']:.1%}")
    elif c["solve_for"] == "Power":
        first = ("Power", f"{o['power']:.0%}", "chance to detect the effect")
    else:
        if c["is_prop"]:
            first = ("Detectable change", f"{o['diff'] * 100:+.2f} pp", f"{o['diff'] / c['baseline']:+.1%} relative")
        else:
            rel = f"{o['diff'] / c['baseline']:+.1%} relative" if c["baseline"] and c["method"] != pc.T_PAIRED else "absolute"
            first = ("Detectable change", f"{o['diff']:+,.3g}", rel)
    if c["one_group"]:
        d = o["design"]
        if c["is_prop"]:
            from statsmodels.stats.proportion import proportion_effectsize
            es = f"h = {abs(proportion_effectsize(c['baseline'] + o['diff'], c['baseline'])):.3f}"
            sub = "Cohen's h vs. benchmark"
        else:
            es = f"d = {abs(o['diff']) / d.sd:.3f}"
            sub = "mean difference ÷ SD of differences"
        second = ("Effect size", es, sub)
    else:
        second = ("Control", fmt_int(o["n_c"]),
                  f"+ {fmt_int(o['n_t'])} per treatment" + (f" × {c['k_treat']}" if c["k_treat"] > 1 else ""))
    third = ("Total users", fmt_int(o["total"]),
             f"{fmt_users(o['rate'])}/day" + (f" at {c['exposure']:.0%} exposure" if c["exposure"] < 1 else ""))
    weeks = o["days"] / 7
    fourth = ("Duration", fmt_days(o["days"]), f"≈ {weeks:.1f} weeks" + (" · run ≥ 7 days" if o["days"] < 7 else ""))
    return [first, second, third, fourth]


def chart_signal_noise(c, o, key):
    d, diff = o["design"], o["diff"]
    n_t = o["n_t"] if not c["one_group"] else None
    se = sampling_se(d, o["n_c"], n_t if n_t else 1, diff) if not c["one_group"] else sampling_se(d, o["n_c"], None, diff)
    scale = 100 if c["is_prop"] else 1
    null_c, alt_c = -c["margin"], diff
    a = o["alpha_adj"]
    if c["alternative"] == "two-sided":
        crit = [null_c - Z(1 - a / 2) * se, null_c + Z(1 - a / 2) * se]
    elif c["alternative"] == "larger":
        crit = [null_c + Z(1 - a) * se]
    else:
        crit = [null_c - Z(1 - a) * se]
    lo, hi = min(null_c, alt_c) - 4 * se, max(null_c, alt_c) + 4 * se
    x = np.linspace(lo, hi, 400)
    f0 = np.exp(-0.5 * ((x - null_c) / se) ** 2)
    f1 = np.exp(-0.5 * ((x - alt_c) / se) ** 2)
    reject = np.zeros_like(x, dtype=bool)
    if c["alternative"] == "two-sided":
        reject = (x <= crit[0]) | (x >= crit[1])
    elif c["alternative"] == "larger":
        reject = x >= crit[0]
    else:
        reject = x <= crit[0]
    xs = x * scale
    fig = base_fig()
    edges = np.flatnonzero(np.diff(np.r_[0, reject.astype(int), 0]))
    for a0, a1 in zip(edges[::2], edges[1::2]):
        seg_x = xs[a0:a1]
        fig.add_trace(go.Scatter(x=np.r_[seg_x, seg_x[::-1]], y=np.r_[f1[a0:a1], np.zeros(a1 - a0)], fill="toself",
                                 mode="none", fillcolor="rgba(217,119,87,0.32)", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=np.r_[seg_x, seg_x[::-1]], y=np.r_[f0[a0:a1], np.zeros(a1 - a0)], fill="toself",
                                 mode="none", fillcolor="rgba(191,77,67,0.55)", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=xs, y=f0, mode="lines", line=dict(color=MUTED, width=1.8, dash="dot"),
                             name="No effect", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=xs, y=f1, mode="lines", line=dict(color=INDIGO, width=2.6), name="Your effect",
                             hoverinfo="skip"))
    for cv in crit:
        fig.add_vline(x=cv * scale, line=dict(color=REF, width=1.2, dash="dash"))
    fig.add_annotation(x=null_c * scale, y=1.04, text="no effect", showarrow=False, font=dict(size=11, color=MUTED),
                       yanchor="bottom")
    fig.add_annotation(x=alt_c * scale, y=1.04, text="your effect", showarrow=False,
                       font=dict(size=11, color=INDIGO), yanchor="bottom")
    fig.update_yaxes(visible=False, range=[0, 1.22])
    fig.update_xaxes(title_text="Observed difference" + (" (pp)" if c["is_prop"] else ""))
    fig.update_layout(hovermode=False)
    show(fig, key)
    return se


def fmt_span(days: float) -> str:
    """Human duration for fractional days."""
    if days < 1 / 24:
        return f"{max(days * 1440, 1):.0f} min"
    if days < 1:
        return f"{days * 24:.1f} h"
    return fmt_days(math.ceil(days - 1e-9))


def time_grid(exact_days: float):
    horizon = float(min(max(2 * exact_days, 1 / 24), 400.0))
    return np.linspace(horizon / 120, horizon, 120), horizon


def time_unit(horizon: float):
    return (24.0, "Hours running") if horizon < 2 else (1.0, "Days running")


def style_time_axis(fig, horizon):
    scale, title = time_unit(horizon)
    if 14 <= horizon <= 120:
        for wk in range(7, int(horizon) + 1, 7):
            fig.add_vline(x=wk, line=dict(color=GRID, width=1))
    fig.update_xaxes(title_text=title, range=[0, horizon * scale])


def chart_power_over_days(c, o, key):
    d, diff = o["design"], o["diff"]

    def pw_at(t):
        n_c = max(o["rate"] * t * o["share_c"], 2)
        n_t = None if c["one_group"] else max(n_c * c["ratio"], 1)
        return pc.power(d, n_c, diff, n_t)

    exact = o["total"] / o["rate"] if c["solve_for"] == "Sample size" else o["days"]
    ts, horizon = time_grid(exact)
    pw = np.array([pw_at(t) for t in ts])
    target = c["target_power"] or 0.8
    fig = base_fig()
    sc, _ = time_unit(horizon)
    unit = "h" if sc == 24 else "Day"
    fig.add_trace(go.Scatter(x=ts * sc, y=pw, mode="lines", line=dict(color=INDIGO, width=2.6, shape="spline"),
                             fill="tozeroy", fillcolor="rgba(217,119,87,0.10)",
                             hovertemplate=unit + " %{x:.1f}: %{y:.0%}<extra></extra>"))
    fig.add_hline(y=target, line=dict(color=REF, dash="dot"))
    mark_t = min(exact, horizon)
    label = f"day {o['days']}" if exact >= 1 else fmt_span(exact)
    fig.add_trace(go.Scatter(x=[mark_t * sc], y=[pw_at(mark_t)], mode="markers+text", text=[label],
                             textposition="middle left" if mark_t > 0.7 * horizon else "middle right",
                             textfont=dict(color=INK, size=11),
                             marker=dict(size=11, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
    style_time_axis(fig, horizon)
    fig.update_yaxes(tickformat=".0%", range=[0, 1.04], title_text="Power")
    show(fig, key)
    wk1 = pw_at(7)
    hit = next((t for t, v in zip(ts, pw) if v >= target), None)
    return wk1, hit


def chart_price_of_precision(c, o, key):
    d, diff = o["design"], o["diff"]
    rel_ok = c["baseline"] and c["method"] != pc.T_PAIRED
    to_x = (lambda e: e / c["baseline"] * 100) if rel_ok else ((lambda e: e * 100) if c["is_prop"] else (lambda e: e))
    x_title = "Change vs. control (%)" if rel_ok else ("Change (pp)" if c["is_prop"] else "Change (units)")
    fig = base_fig()
    note = ""
    if c["solve_for"] == "MDE":
        horizon = int(min(max(o["days"] * 2, 28), 120))
        grid_days = sorted(set(np.linspace(3, horizon, 18).round().astype(int)))
        xs, ys = [], []
        for t in grid_days:
            n_c = o["rate"] * t * o["share_c"]
            n_t = None if c["one_group"] else n_c * c["ratio"]
            m = c_solve_mde(d, n_c, c["target_power"], c["direction"], n_t)
            if m is not None:
                xs.append(t)
                ys.append(abs(to_x(m)))
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines+markers", line=dict(color=TEAL, width=2.6, shape="spline"),
                                 marker=dict(size=5), hovertemplate="Day %{x}: %{y:.3g}<extra></extra>"))
        fig.add_trace(go.Scatter(x=[o["days"]], y=[abs(to_x(o["diff"]))], mode="markers",
                                 marker=dict(size=12, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
        fig.update_xaxes(title_text="Test length (days)")
        fig.update_yaxes(title_text="Smallest detectable " + ("change %" if rel_ok else "change"), rangemode="tozero")
        if len(ys) > 2:
            note = f"At day {xs[0]}: <b>±{ys[0]:.3g}</b> · at day {xs[-1]}: <b>±{ys[-1]:.3g}</b>"
        show(fig, key)
        return note
    sign = 1 if diff + c["margin"] >= 0 else -1
    base_eff = abs(diff + c["margin"])
    factors = np.linspace(0.35, 2.5, 26)
    effs = [-c["margin"] + sign * base_eff * f for f in factors]
    if c["is_prop"]:
        effs = [e for e in effs if 0 < c["baseline"] + e < 1]
    if c["solve_for"] == "Sample size":
        xs, ys = [], []
        for e in effs:
            r = c_solve_n(d, e, c["target_power"])
            if r:
                tot = r.n_control + (0 if c["one_group"] else c["k_treat"] * r.n_treatment)
                xs.append(to_x(e))
                ys.append(tot / o["rate"])
        hours = bool(ys) and max(ys) < 3
        k_t, unit = (24.0, "hours") if hours else (1.0, "days")
        fig.add_trace(go.Scatter(x=xs, y=[y * k_t for y in ys], mode="lines",
                                 line=dict(color=TEAL, width=2.6, shape="spline"),
                                 fill="tozeroy", fillcolor="rgba(106,155,204,0.12)",
                                 hovertemplate="%{x:.3g}: %{y:,.1f} " + unit + "<extra></extra>"))
        fig.add_trace(go.Scatter(x=[to_x(diff)], y=[o["total"] / o["rate"] * k_t], mode="markers",
                                 marker=dict(size=12, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
        fig.update_yaxes(type="log", title_text=f"{unit.capitalize()} needed (log)", tickformat=",.3~g")
        half = -c["margin"] + sign * base_eff * 0.5
        r = c_solve_n(d, half, c["target_power"]) if (not c["is_prop"] or 0 < c["baseline"] + half < 1) else None
        if r:
            tot = r.n_control + (0 if c["one_group"] else c["k_treat"] * r.n_treatment)
            note = (f"Half the change ({to_x(half):+.3g}{'%' if rel_ok else ''}) needs "
                    f"<b>{fmt_span(tot / o['rate'])}</b> — about "
                    f"{tot / max(o['total'], 1):.1f}× the users.")
    else:
        ys = [pc.power(d, o["n_c"], e, o["n_t"]) for e in effs]
        fig.add_trace(go.Scatter(x=[to_x(e) for e in effs], y=ys, mode="lines",
                                 line=dict(color=TEAL, width=2.6, shape="spline"),
                                 hovertemplate="%{x:.3g}: %{y:.0%}<extra></extra>"))
        fig.add_trace(go.Scatter(x=[to_x(diff)], y=[o["power"]], mode="markers",
                                 marker=dict(size=12, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
        fig.add_hline(y=0.8, line=dict(color=REF, dash="dot"))
        fig.update_yaxes(tickformat=".0%", range=[0, 1.04], title_text="Power")
        sub = [e for e, y in zip(effs, ys) if y >= 0.8]
        if sub:
            note = f"80% power needs a change of at least <b>{to_x(min(sub, key=abs)):+.3g}{'%' if rel_ok else ''}</b>."
    fig.update_xaxes(title_text=x_title)
    show(fig, key)
    return note


def details_toolbar(c, o):
    cols = st.columns([1.25, 1.05, 1.05, 2.9])
    with cols[0].popover("Sensitivity", icon=":material/table_chart:", width="stretch"):
        if c["solve_for"] != "Sample size":
            st.caption("Switch to Solve for: Sample size to see the sensitivity grid.")
        else:
            d = o["design"]
            sign = 1 if o["diff"] + c["margin"] >= 0 else -1
            base_eff = abs(o["diff"] + c["margin"])
            rows = []
            for f in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
                e = -c["margin"] + sign * base_eff * f
                if c["is_prop"] and not 0 < c["baseline"] + e < 1:
                    continue
                row = {"Change": describe_change(c, e).replace("<b>", "").replace("</b>", "")}
                for pw_t in (0.8, 0.9, 0.95):
                    r = c_solve_n(d, e, pw_t)
                    tot = (r.n_control + (0 if c["one_group"] else c["k_treat"] * r.n_treatment)) if r else None
                    row[f"Users @{pw_t:.0%}"] = f"{tot:,}" if tot else "—"
                    row[f"Days @{pw_t:.0%}"] = pc.days_needed(tot, c["daily"], c["exposure"]) if tot else None
                rows.append(row)
            st.dataframe(pd.DataFrame(rows), hide_index=True)
    with cols[1].popover("Method", icon=":material/functions:", width="stretch"):
        st.markdown(
            f"**Test** `{c['method']}` · **alternative** {c['alternative']} · **α per comparison** "
            f"{o['alpha_adj']:.4g}" + (f" · **margin** {c['margin']:g}" if c["margin"] else "") + "\n\n"
            "Power comes from statsmodels. Sample size and MDE are found by root-finding on that power function "
            "and rounded up to whole users (treatment = ⌈ratio × control⌉). Fixed horizon: analyse once at the "
            "end; peeking needs a sequential test such as mSPRT. Chapter 1 uses a normal approximation for the "
            "picture only.")
        if c["solve_for"] == "Sample size":
            approx = pc.normal_approx_n_control(o["design"], o["diff"], c["target_power"])
            st.markdown(f"Normal-approximation cross-check: **{approx:,.1f}** vs. solver **{fmt_int(o['n_c'])}** "
                        f"({'users' if c['one_group'] else 'control'}).")
    plan = [("Design", c["p"]), ("Test", c["method"]), ("Hypothesis", c["test_type"]),
            ("Alternative", c["alternative"]), ("Alpha per comparison", f"{o['alpha_adj']:.4g}"),
            ("Baseline", f"{c['baseline']:g}"), ("SD", f"{c['sd']:g}" if c["sd"] else "—"),
            ("Effect (absolute)", f"{o['diff']:.6g}"), ("Margin", f"{c['margin']:g}"),
            ("Treatments", str(c["k_treat"])), ("Allocation ratio", f"{c['ratio']:g}"), ("CUPED rho", f"{c['rho']:g}"),
            ("Users per day", fmt_int(c["daily"])), ("Exposure", f"{c['exposure']:.0%}"),
            ("Control / sample size", fmt_int(o["n_c"])),
            ("Each treatment", fmt_int(o["n_t"]) if o["n_t"] else "—"), ("Total users", fmt_int(o["total"])),
            ("Days", str(o["days"])), ("Power", f"{o['power']:.4f}")]
    buf = io.StringIO()
    pd.DataFrame(plan, columns=["Item", "Value"]).to_csv(buf, index=False)
    cols[2].download_button("Plan CSV", buf.getvalue(), "experiment_plan.csv", "text/csv",
                            icon=":material/download:", width="stretch", key=f"{c['p']}_dl")
    cols[3].markdown('<div class="toolbar-note">Edit inputs in the left panel · press <b>Calculate</b> or Enter</div>',
                     unsafe_allow_html=True)


def render_design(p: str, one_group: bool):
    c = design_inputs(p, one_group)
    o = compute(c)
    if o["error"]:
        html('<div class="hero"><div class="eyebrow">Check the inputs</div>'
             '<div class="headline">This design can\'t be evaluated yet.</div></div>')
        err(o["error"])
        return
    eyebrow, text, verdict = story_header(c, o)
    html(f'<div class="hero"><div class="eyebrow">{eyebrow}</div><div class="headline">{text}</div>{verdict}</div>')
    html(ribbon_html(c, o))
    html(kpi_html(kpis_for(c, o)))

    col1, col2, col3 = st.columns(3, gap="small")
    with col1.container(key=f"card_signal_{p}"):
        n_t = o["n_t"] if o["n_t"] else None
        se = sampling_se(o["design"], o["n_c"], n_t if n_t else 1, o["diff"]) if not one_group else \
            sampling_se(o["design"], o["n_c"], None, o["diff"])
        unit = " pp" if c["is_prop"] else ""
        sc = 100 if c["is_prop"] else 1
        snr = abs(o["diff"] + c["margin"]) / se
        chapter(1, "Signal vs. noise",
                f"Your effect ({o['diff'] * sc:+.3g}{unit}) against noise of ±{se * sc:.3g}{unit}: "
                f"signal-to-noise <b>{snr:.1f}</b>. Clay area = power; dark-red tails = false-alarm risk α.")
        chart_signal_noise(c, o, f"sig_{p}")
    with col2.container(key=f"card_days_{p}"):
        horizon_note = st.empty()  # header is filled after the chart computes its numbers
        wk1, hit = chart_power_over_days(c, o, f"days_{p}")
        target = c["target_power"] or 0.8
        if hit is None:
            hit_txt = f"stays below {target:.0%} in this window"
        elif hit < 1:
            hit_txt = f"reaches {target:.0%} within <b>{fmt_span(hit)}</b>"
        else:
            hit_txt = f"reaches {target:.0%} on <b>day {math.ceil(hit - 1e-9)}</b>"
        with horizon_note.container():
            chapter(2, "Evidence builds day by day", f"After one week power is <b>{wk1:.0%}</b>; it {hit_txt}. "
                                                      "Stopping early throws that evidence away.")
    with col3.container(key=f"card_price_{p}"):
        head = st.empty()
        body = st.empty()
        with body.container():
            note = chart_price_of_precision(c, o, f"price_{p}")
        with head.container():
            title = "What you can detect over time" if c["solve_for"] == "MDE" else (
                "The price of precision" if c["solve_for"] == "Sample size" else "Power across effect sizes")
            default_note = "Smaller effects cost disproportionately more time: halving the effect ≈ 4× the users."
            chapter(3, title, note or default_note)
    details_toolbar(c, o)


# ================================================================ multi-group ===
def render_multi():
    p = "mg"
    with st.sidebar:
        html('<div class="side-h">The question</div>')
        metric = seg("Metric", ["Average (ANOVA)", "Conversion (χ²)"], "Average (ANOVA)", f"{p}_metric")
        is_prop = metric.startswith("Conversion")
        solve_for = seg("Solve for", ["Sample size", "Power"], "Sample size", f"{p}_solve")
        html('<div class="side-h">The numbers</div>')
        with st.form(f"{p}_form", border=False):
            if is_prop:
                vals = st.text_input("Expected rate per group (%)", "10, 10.5, 11", key=f"{p}_rates",
                                     help="Comma-separated, one value per group")
                sd = None
            else:
                vals = st.text_input("Expected mean per group", "50, 52, 53", key=f"{p}_means",
                                     help="Comma-separated, one value per group")
                sd = st.number_input("Common std. deviation", 0.0001, value=20.0, step=1.0, key=f"{p}_sd")
            c1, c2 = st.columns(2)
            alpha = c1.number_input("Significance α", 0.0001, 0.5, 0.05, 0.005, format="%.3f", key=f"{p}_alpha")
            target_power = c2.number_input("Target power", 0.5, 0.999, 0.8, 0.05, format="%.2f", key=f"{p}_power") \
                if solve_for == "Sample size" else None
            n_per_group = c2.number_input("Users / group", 2, value=5_000, step=500, key=f"{p}_n") \
                if solve_for == "Power" else None
            c3, c4 = st.columns(2)
            daily = c3.number_input("Users / day", 1, value=10_000, step=1_000, key=f"{p}_daily")
            exposure = c4.number_input("Traffic in test %", 1.0, 100.0, 100.0, 5.0, key=f"{p}_exp") / 100
            st.form_submit_button("Calculate", type="primary", key=f"{p}_calc")

    try:
        xs = [float(v) for v in vals.replace(";", ",").split(",") if v.strip()]
    except ValueError:
        err("Enter numbers separated by commas.")
        return
    k = len(xs)
    if k < 2:
        err("Enter at least two groups.")
        return
    if is_prop and not all(0 < x < 100 for x in xs):
        err("Rates must be between 0 and 100%.")
        return
    if is_prop:
        es, es_name, solver = pc.cohens_w_rates([x / 100 for x in xs]), "Cohen's w", pc.chisq_solve
    else:
        es, es_name, solver = pc.cohens_f(xs, sd), "Cohen's f", pc.anova_solve
    if es == 0:
        err("All groups are equal, so there is no difference to detect.")
        return
    rate = daily * exposure
    if solve_for == "Sample size":
        per = math.ceil(solver(k, alpha, es, None, target_power) / k - 1e-9)
        total = per * k
        power = solver(k, alpha, es, total, None)
    else:
        per, total = int(n_per_group), int(n_per_group) * k
        power = solver(k, alpha, es, total, None)
    days = pc.days_needed(total, daily, exposure)

    vals_txt = ", ".join(f"{x:g}{'%' if is_prop else ''}" for x in xs)
    test = "χ² test" if is_prop else "one-way ANOVA"
    if solve_for == "Sample size":
        text = (f"To tell whether <b>any of the {k} groups differ</b> ({vals_txt}) with <b>{target_power:.0%} power</b>, "
                f"you need <b>{fmt_int(per)} users per group</b> — {fmt_int(total)} in total, "
                f"<b>{fmt_days(days)}</b> at {fmt_users(rate)} users a day.")
        verdict = verdict_html("good", "Ready to run") if days <= 14 else (
            verdict_html("warn", "Long but feasible") if days <= 42 else
            verdict_html("bad", "Rethink the design", "groups are too close together"))
    else:
        text = (f"With <b>{fmt_int(per)} users per group</b>, the {test} has a <b>{power:.0%} chance</b> of "
                f"detecting that the {k} groups differ ({vals_txt}).")
        verdict = verdict_html("good", "Well powered") if power >= 0.8 else verdict_html("warn", "Under-powered")
    html(f'<div class="hero"><div class="eyebrow">Multi-group test plan · {test}</div>'
         f'<div class="headline">{text}</div>{verdict}</div>')
    chips = [f'<span class="chip"><i>Groups</i>{k}</span>', f'<span class="chip"><i>Expected</i>{vals_txt}</span>']
    if sd:
        chips.append(f'<span class="chip"><i>SD</i>{sd:g}</span>')
    chips += [f'<span class="chip"><i>{es_name}</i>{es:.3f}</span>', f'<span class="chip"><i>α</i>{alpha:g}</span>',
              f'<span class="chip"><i>Traffic</i>{fmt_users(daily)}/day</span>']
    html('<div class="ribbon"><span class="lead">Assumptions</span>' + '<span class="arrow">›</span>'.join(chips) + "</div>")
    html(kpi_html([("Users per group", fmt_int(per), f"{k} equal groups"), ("Total users", fmt_int(total), test),
                   ("Power", f"{power:.0%}", "omnibus test"), ("Duration", fmt_days(days), f"≈ {days / 7:.1f} weeks")]))

    col1, col2, col3 = st.columns(3, gap="small")
    with col1.container(key="card_mg_groups"):
        if is_prop:
            ses = [math.sqrt(x / 100 * (1 - x / 100) / per) * 100 for x in xs]
        else:
            ses = [sd / math.sqrt(per) for _ in xs]
        chapter(1, "What you expect to see", f"Bars show 95% intervals at {fmt_int(per)} users per group — the "
                                             "more they separate, the easier the call.")
        fig = base_fig()
        names = [f"G{i + 1}" for i in range(k)]
        fig.add_trace(go.Bar(x=names, y=xs, marker=dict(color=[CLAY, SKY, OLIVE, KRAFT, "#9A8FB8", FIG] * 3,
                                                        opacity=0.85),
                             error_y=dict(type="data", array=[1.96 * s for s in ses], color=INK, thickness=1.4, width=8),
                             hovertemplate="%{x}: %{y:.4g}<extra></extra>"))
        lo = min(x - 3 * s for x, s in zip(xs, ses))
        hi = max(x + 3 * s for x, s in zip(xs, ses))
        fig.update_yaxes(range=[lo, hi], title_text="Rate (%)" if is_prop else "Mean")
        show(fig, "mg_bars")
    with col2.container(key="card_mg_days"):
        ts, horizon = time_grid(total / rate)
        pw = [solver(k, alpha, es, max(rate * t, 2 * k), None) for t in ts]
        tgt = target_power or 0.8
        hit = next((t for t, v in zip(ts, pw) if v >= tgt), None)
        wk1 = solver(k, alpha, es, rate * 7, None)
        chapter(2, "Evidence builds day by day",
                f"After one week power is <b>{wk1:.0%}</b>"
                + ((f"; it reaches {tgt:.0%} within <b>{fmt_span(hit)}</b>." if hit < 1 else
                    f"; it reaches {tgt:.0%} on <b>day {math.ceil(hit - 1e-9)}</b>.") if hit else "."))
        fig = base_fig()
        sc, _ = time_unit(horizon)
        fig.add_trace(go.Scatter(x=ts * sc, y=pw, mode="lines", line=dict(color=INDIGO, width=2.6, shape="spline"),
                                 fill="tozeroy", fillcolor="rgba(217,119,87,0.10)",
                                 hovertemplate="%{x:.1f}: %{y:.0%}<extra></extra>"))
        fig.add_hline(y=tgt, line=dict(color=REF, dash="dot"))
        fig.add_trace(go.Scatter(x=[min(total / rate, horizon) * sc], y=[power], mode="markers",
                                 marker=dict(size=11, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
        style_time_axis(fig, horizon)
        fig.update_yaxes(tickformat=".0%", range=[0, 1.04], title_text="Power")
        show(fig, "mg_days")
    with col3.container(key="card_mg_n"):
        chapter(3, "Power vs. users per group", f"{es_name} = {es:.3f}. Each marker is your current plan.")
        grid = np.linspace(max(2, per * 0.1), per * 2.5, 60)
        fig = base_fig()
        fig.add_trace(go.Scatter(x=grid, y=[solver(k, alpha, es, n * k, None) for n in grid], mode="lines",
                                 line=dict(color=TEAL, width=2.6, shape="spline"),
                                 hovertemplate="%{x:,.0f}/group: %{y:.0%}<extra></extra>"))
        fig.add_trace(go.Scatter(x=[per], y=[power], mode="markers",
                                 marker=dict(size=12, color=INK, line=dict(color="#FAF9F5", width=2)), hoverinfo="skip"))
        fig.update_yaxes(tickformat=".0%", range=[0, 1.04], title_text="Power")
        fig.update_xaxes(title_text="Users per group")
        show(fig, "mg_n")


# =================================================================== methods ====
def render_methods():
    html('<div class="hero"><div class="eyebrow">How the numbers are made</div><div class="headline">Every power '
         'number comes from <b>statsmodels</b>. Sample size and MDE are found by root-finding on that power '
         'function, then rounded up to whole users.</div></div>')
    cards = [
        ("Two proportions", "Two-proportion z-test via <code>power_proportions_2indep</code>, or the arcsine "
                            "version with <code>NormalIndPower</code> + Cohen's h."),
        ("Two means", "<code>TTestIndPower</code> (t-test) or <code>NormalIndPower</code> (z-test). "
                      "Effect size d = change ÷ SD."),
        ("One group", "Rate vs. benchmark: <code>NormalIndPower(ratio=0)</code>. Paired or one-sample mean: "
                      "<code>TTestPower</code> with d = mean difference ÷ SD of differences."),
        ("3+ groups", "Means: <code>FTestAnovaPower</code> with Cohen's f. Conversion: "
                      "<code>GofChisquarePower</code> on a 2 × k table with Cohen's w (df = k − 1)."),
        ("Alternatives", "Two-sided tests any difference; one-sided tests a single direction and needs fewer "
                         "users but cannot detect the other direction."),
        ("Non-inferiority", "H0: treatment − control ≤ −margin, one-sided. For proportions statsmodels supports "
                            "only equality, so the app uses a Wald z-test with unpooled variance "
                            "(<code>normal_power_het</code>)."),
        ("Allocation & multiple arms", "Ratio = treatment ÷ control size. With k treatments the total is "
                                       "control + k × treatment and α can be Bonferroni-split."),
        ("CUPED", "A pre-period covariate with correlation ρ cuts variance by 1 − ρ², so n users act like "
                  "n ÷ (1 − ρ²)."),
        ("Validated", "Matches G*Power and Cohen's tables: 64/group for d = 0.5, 34 pairs for paired d = 0.5, "
                      "159 total for ANOVA f = 0.25 (k = 3), 88 for χ² w = 0.3."),
    ]
    html('<div class="mgrid">' + "".join(f'<div class="mcard"><h4>{t}</h4><p>{b}</p></div>' for t, b in cards)
         + "</div>")


# ====================================================================== route ====
if view == "ab":
    render_design("ab", one_group=False)
elif view == "one":
    render_design("one", one_group=True)
elif view == "multi":
    render_multi()
else:
    render_methods()
