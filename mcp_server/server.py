"""Experiment design MCP server.

A thin MCP layer over the shared analytics core:
  core/semantic.py   metric definitions (same YAML as the dashboard)
  core/backends.py   warehouse access (Databricks SQL, or DuckDB demo data)
  core/baselines.py  historical baselines + traffic from the warehouse
  core/power.py      sample size / MDE math (your calculator)

Run:
  python server.py                      # stdio (Claude Desktop / Claude Code, local)
  python server.py --transport http     # Streamable HTTP at /mcp (Databricks Apps)
"""

from __future__ import annotations

import argparse
import functools
import json
import logging
import math
import os
import sys
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import Context, FastMCP
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from core import power as pw
from core.backends import make_backend
from core.baselines import metric_baseline
from core.semantic import SemanticError, SemanticLayer

# stdio servers must never write to stdout: it carries the protocol. Logs go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("exp_design_mcp")

HERE = Path(__file__).parent
SEMANTIC_PATH = Path(os.environ.get("PA_SEMANTIC_LAYER", HERE / "config" / "semantic_layer.yaml"))

# --------------------------------------------------------------------------- server identity
mcp = FastMCP(
    "experiment-design",
    instructions=(
        "Tools for planning product A/B tests on governed metrics. "
        "Workflow: list_metrics -> get_metric_baseline (real historical rate/std/traffic) -> "
        "estimate_duration (how many weeks for a given lift) or calculate_sample_size / "
        "calculate_mde for what-if math. Prefer warehouse baselines over guessed numbers. "
        "Always state the assumptions (alpha, power, sidedness, variants, CUPED) and round "
        "durations up to whole weeks. Point users to methodology://sample-size for formulas."
    ),
    stateless_http=True,   # any replica can serve any request; no session affinity needed
)


# --------------------------------------------------------------------------- shared state
@functools.lru_cache(maxsize=1)
def runtime() -> tuple[Any, SemanticLayer]:
    """Created on first use so the server starts fast; demo data loads here."""
    backend, catalog, schema = make_backend()
    layer = SemanticLayer.load(SEMANTIC_PATH, catalog, schema)
    log.info("backend=%s catalog=%s schema=%s", backend.name, catalog, schema)
    return backend, layer


def user_token(ctx: Context | None) -> str | None:
    """On Databricks Apps with user authorization on, the caller's token arrives in a header.

    Using it means queries run as the person asking, so Unity Catalog permissions apply.
    Without it (local runs, or user auth off) the app's own identity is used.
    """
    if ctx is None or os.environ.get("PA_MCP_ON_BEHALF_OF_USER", "false").lower() != "true":
        return None
    try:
        request = ctx.request_context.request
        return request.headers.get("x-forwarded-access-token") if request else None
    except Exception:  # stdio has no HTTP request
        return None


def caller(ctx: Context | None) -> str:
    try:
        request = ctx.request_context.request  # type: ignore[union-attr]
        return request.headers.get("x-forwarded-email") or "unknown"
    except Exception:
        return "local"


def audit(tool: str, ctx: Context | None, args: dict, started: float, ok: bool) -> None:
    """One JSON line per call: who asked what. Ship these to a table to measure adoption."""
    log.info("audit %s", json.dumps({
        "tool": tool, "user": caller(ctx), "args": args, "ok": ok,
        "ms": round((time.time() - started) * 1000),
    }, default=str))


def tidy(obj: Any) -> Any:
    """Round floats so results are readable and cheap in tokens."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return float(f"{obj:.4g}") if abs(obj) < 1000 else round(obj, 1)
    if isinstance(obj, dict):
        return {k: tidy(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [tidy(v) for v in obj]
    return obj


def design(alpha: float, power_: float, n_variants: int, two_sided: bool, treatment_ratio: float,
           cuped_variance_reduction: float) -> pw.Design:
    if not 0 <= cuped_variance_reduction <= 0.9:
        raise ValueError("cuped_variance_reduction must be between 0 and 0.9")
    return pw.Design(alpha=alpha, power=power_, n_variants=n_variants, two_sided=two_sided,
                        treatment_ratio=treatment_ratio, cuped_rho=math.sqrt(cuped_variance_reduction))


# Reusable argument types. Field descriptions become the JSON schema the model reads.
Alpha = Annotated[float, Field(description="Significance level, family-wise across arms", gt=0, lt=0.5)]
Power = Annotated[float, Field(description="Statistical power (1 - beta)", ge=0.5, lt=1)]
Variants = Annotated[int, Field(description="Number of variants including control", ge=2, le=10)]
Ratio = Annotated[float, Field(description="Users per treatment arm / users in control. 1 = equal split", ge=0.1, le=10)]
Cuped = Annotated[float, Field(description="Expected CUPED variance reduction, 0-0.9. Get it from get_metric_baseline", ge=0, le=0.9)]
Filters = Annotated[dict[str, str | list[str]] | None,
                    Field(description='Segment filters on dimensions, e.g. {"platform": ["ios", "android"], "country": "US"}')]


# --------------------------------------------------------------------------- tools
@mcp.tool()
def list_metrics() -> dict:
    """List governed metrics that can be used as A/B test outcomes, plus the dimensions you can filter on.

    Binary metrics (did the user do X) use conversion math; continuous metrics (how much) use mean/std math.
    """
    _, layer = runtime()
    metrics = []
    for m in layer.metrics.values():
        if m.type != "simple":
            continue
        metrics.append({
            "name": m.name, "label": m.label, "description": m.description.strip(),
            "type": "binary" if m.agg == "count_distinct" else "continuous",
            "owner": m.owner, "caveats": m.caveats,
        })
    dims = {k: v.get("description", "") for k, v in layer.dimensions.items()}
    return {"metrics": metrics, "dimensions": dims,
            "note": "Ratio metrics (e.g. conversion_rate) are analysed through their user-level numerator."}


@mcp.tool()
def get_metric_baseline(
    metric: Annotated[str, Field(description="Metric name from list_metrics")],
    trigger_event: Annotated[str, Field(description="Event that makes a user eligible / exposed, e.g. app_open or paywall_view")] = "app_open",
    lookback_days: Annotated[int, Field(description="Window length; match the planned test length if known", ge=1, le=90)] = 28,
    filters: Filters = None,
    as_of: Annotated[str | None, Field(description="End date YYYY-MM-DD; default = latest data")] = None,
    ctx: Context | None = None,
) -> dict:
    """Historical baseline for a metric from the warehouse: eligible users in the window, user-level
    mean and std, and the CUPED correlation with the preceding window. Use these numbers as inputs
    to the sample size tools instead of guessing."""
    t0, args = time.time(), {"metric": metric, "trigger_event": trigger_event, "days": lookback_days, "filters": filters}
    try:
        backend, layer = runtime()
        out = metric_baseline(layer, backend, metric, trigger_event, lookback_days, as_of, filters, user_token(ctx))
        out["eligible_users_per_day_avg"] = out["eligible_users"] / lookback_days
        audit("get_metric_baseline", ctx, args, t0, True)
        return tidy(out)
    except Exception:
        audit("get_metric_baseline", ctx, args, t0, False)
        raise


@mcp.tool()
def calculate_sample_size(
    metric_type: Literal["binary", "continuous"],
    baseline: Annotated[float, Field(description="Binary: baseline rate (0-1). Continuous: baseline mean per user")],
    mde_relative: Annotated[float, Field(description="Minimum detectable effect as relative lift, e.g. 0.05 = +5%")],
    std: Annotated[float | None, Field(description="User-level standard deviation (continuous metrics only)")] = None,
    alpha: Alpha = 0.05,
    power: Power = 0.8,
    n_variants: Variants = 2,
    two_sided: bool = True,
    treatment_ratio: Ratio = 1.0,
    cuped_variance_reduction: Cuped = 0.0,
) -> dict:
    """Users needed per variant (and in total) to detect a given relative lift. Pure calculation:
    no data access. Multiple treatment arms are Bonferroni-corrected."""
    d = design(alpha, power, n_variants, two_sided, treatment_ratio, cuped_variance_reduction)
    if metric_type == "binary":
        out = pw.sample_size_binary(baseline, mde_relative, d)
    else:
        if std is None:
            raise ValueError("std is required for continuous metrics (get it from get_metric_baseline)")
        out = pw.sample_size_continuous(baseline, std, mde_relative, d)
    if cuped_variance_reduction:
        raw = design(alpha, power, n_variants, two_sided, treatment_ratio, 0.0)
        no_cuped = (pw.sample_size_binary(baseline, mde_relative, raw) if metric_type == "binary"
                    else pw.sample_size_continuous(baseline, std, mde_relative, raw))  # type: ignore[arg-type]
        out["total_users_without_cuped"] = no_cuped["total_users"]
    return tidy(out)


@mcp.tool()
def calculate_mde(
    metric_type: Literal["binary", "continuous"],
    baseline: Annotated[float, Field(description="Binary: baseline rate (0-1). Continuous: baseline mean per user")],
    total_users: Annotated[int, Field(description="Users available for the whole experiment, all arms", ge=100)],
    std: Annotated[float | None, Field(description="User-level std (continuous only)")] = None,
    alpha: Alpha = 0.05,
    power: Power = 0.8,
    n_variants: Variants = 2,
    two_sided: bool = True,
    treatment_ratio: Ratio = 1.0,
    cuped_variance_reduction: Cuped = 0.0,
) -> dict:
    """Smallest relative lift detectable with a fixed number of users. Use it when traffic is fixed
    and the question is 'is this test worth running?'."""
    d = design(alpha, power, n_variants, two_sided, treatment_ratio, cuped_variance_reduction)
    n_c = int(total_users * pw.control_share(d))
    if metric_type == "binary":
        out = pw.mde_binary(baseline, n_c, d)
    else:
        if std is None:
            raise ValueError("std is required for continuous metrics")
        out = pw.mde_continuous(baseline, std, n_c, d)
    out["total_users"] = total_users
    return tidy(out)


@mcp.tool()
def estimate_duration(
    metric: Annotated[str, Field(description="Metric name from list_metrics")],
    mde_relative: Annotated[float, Field(description="Target relative lift to detect, e.g. 0.03 = +3%", gt=0, lt=5)],
    trigger_event: Annotated[str, Field(description="Event at which users enter the test, e.g. app_open or paywall_view")] = "app_open",
    traffic_share: Annotated[float, Field(description="Share of eligible traffic in the test, 0-1", gt=0, le=1)] = 1.0,
    filters: Filters = None,
    max_weeks: Annotated[int, Field(description="Longest duration to evaluate", ge=1, le=8)] = 6,
    use_cuped: Annotated[bool, Field(description="Apply CUPED with the variance reduction measured in history")] = True,
    alpha: Alpha = 0.05,
    power: Power = 0.8,
    n_variants: Variants = 2,
    treatment_ratio: Ratio = 1.0,
    ctx: Context | None = None,
) -> dict:
    """How many weeks a test needs to detect a lift, from real traffic and baselines in the warehouse.

    For each candidate duration (1..max_weeks weeks) it measures how many eligible users a test that
    long would have enrolled and the metric's baseline over that window, then reports the MDE you
    could detect and whether the target lift is reachable. Durations are whole weeks."""
    t0 = time.time()
    args = {"metric": metric, "mde": mde_relative, "trigger": trigger_event, "share": traffic_share, "filters": filters}
    try:
        backend, layer = runtime()
        token = user_token(ctx)
        from core.baselines import latest_date
        as_of = str(latest_date(layer, backend, token))
        weeks, recommended = [], None
        for w in range(1, max_weeks + 1):
            b = metric_baseline(layer, backend, metric, trigger_event, 7 * w, as_of, filters, token)
            vr = (b["cuped_variance_reduction"] if use_cuped else 0.0)
            d = design(alpha, power, n_variants, True, treatment_ratio, min(vr, 0.9))
            users = int(b["eligible_users"] * traffic_share)
            n_c = int(users * pw.control_share(d))
            if b["metric_type"] == "binary":
                mde = pw.mde_binary(b["mean"], n_c, d)["mde_relative"] if 0 < b["mean"] < 1 else None
                need = pw.sample_size_binary(b["mean"], mde_relative, d)["total_users"] if 0 < b["mean"] < 1 else None
            else:
                mde = pw.mde_continuous(b["mean"], b["std"], n_c, d)["mde_relative"]
                need = pw.sample_size_continuous(b["mean"], b["std"], mde_relative, d)["total_users"]
            enough = need is not None and users >= need
            weeks.append({"weeks": w, "users_enrolled": users, "baseline": b["mean"], "std": b["std"],
                          "cuped_variance_reduction": vr, "detectable_mde": mde,
                          "users_needed_for_target": need, "sufficient": enough})
            if enough and recommended is None:
                recommended = w
        out = {
            "metric": metric, "target_mde_relative": mde_relative, "trigger_event": trigger_event,
            "traffic_share": traffic_share, "filters": filters or {}, "data_through": as_of,
            "by_duration": weeks,
            "recommended_weeks": recommended,
            "summary": (f"Run for {recommended} week(s) to detect a {mde_relative:.1%} lift."
                        if recommended else
                        f"A {mde_relative:.1%} lift is not reachable in {max_weeks} weeks at this traffic; "
                        f"consider a larger MDE, more traffic share, CUPED, or a more sensitive metric."),
            "assumptions": {"alpha": alpha, "power": power, "two_sided": True, "n_variants": n_variants,
                            "treatment_ratio": treatment_ratio, "cuped": use_cuped},
        }
        audit("estimate_duration", ctx, args, t0, True)
        return tidy(out)
    except Exception:
        audit("estimate_duration", ctx, args, t0, False)
        raise


# --------------------------------------------------------------------------- resources
@mcp.resource("methodology://sample-size", mime_type="text/markdown")
def methodology() -> str:
    """Formulas, assumptions and caveats behind every number these tools return."""
    return pw.METHODOLOGY


@mcp.resource("semantic://metrics", mime_type="application/yaml")
def semantic_layer() -> str:
    """The governed metric definitions (same YAML the dashboard uses)."""
    return SEMANTIC_PATH.read_text()


# --------------------------------------------------------------------------- prompts
@mcp.prompt()
def plan_experiment(hypothesis: str, primary_metric: str = "", segment: str = "all users") -> str:
    """Turn a hypothesis into a sized test plan."""
    return f"""Help me plan an A/B test.

Hypothesis: {hypothesis}
Primary metric: {primary_metric or "suggest one from list_metrics"}
Segment: {segment}

Steps:
1. Pick the primary metric (call list_metrics) and the trigger event where users are first exposed.
2. Call get_metric_baseline for that metric, trigger and segment.
3. Call estimate_duration for lifts of 2%, 5% and 10% so I can see the trade-off.
4. Recommend a design: duration in whole weeks, traffic share, CUPED on/off, number of variants.
5. Suggest 2-3 guardrail metrics and remind me to monitor SRM daily.
Keep it to one short table plus a few bullets; state the assumptions."""


@mcp.prompt()
def is_this_test_worth_running(metric: str, expected_lift: str, weeks: str = "2") -> str:
    """Quick go/no-go: can a test of this length detect the lift we expect?"""
    return (f"Can a {weeks}-week test detect a {expected_lift} lift in {metric}? Use get_metric_baseline and "
            f"estimate_duration. Answer go / no-go first, then the MDE we'd actually have and what would make it viable.")


# --------------------------------------------------------------------------- plain HTTP route
@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "server": "experiment-design"})


# --------------------------------------------------------------------------- entry point
def configure_http() -> None:
    """Bind for Databricks Apps and accept the app's own domain in the Host header.

    FastMCP defaults to 127.0.0.1 and, for that host, turns on DNS-rebinding protection that
    only accepts Host: localhost. Behind Databricks Apps every request arrives with
    Host: <app>.databricksapps.com, so that default rejects all traffic (HTTP 421). The
    Databricks Apps proxy authenticates every request before it reaches us, so we allow any
    host here. Set MCP_ALLOWED_HOSTS (comma-separated, e.g. "*.databricksapps.com") to pin it.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    mcp.settings.host = os.environ.get("MCP_BIND_HOST", "0.0.0.0")
    mcp.settings.port = int(os.environ.get("DATABRICKS_APP_PORT", os.environ.get("PORT", 8000)))
    allowed = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=bool(allowed), allowed_hosts=allowed, allowed_origins=[],
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    args = parser.parse_args()
    if args.transport == "http":
        configure_http()
        log.info("serving MCP over Streamable HTTP on :%s/mcp", mcp.settings.port)
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
