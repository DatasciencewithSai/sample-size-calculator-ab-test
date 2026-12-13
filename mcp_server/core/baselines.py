"""Historical baselines for experiment design, computed in the warehouse.

For a metric, an eligibility (trigger) event and a window of D days, returns
what a test of length D would have seen: eligible users, the user-level mean
and std of the metric, and the CUPED correlation with the preceding D days.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .semantic import SemanticError, SemanticLayer, quote


def latest_date(layer: SemanticLayer, backend, user_token: str | None = None) -> dt.date:
    t = layer.tables["events"]
    rows = backend.query(f"SELECT MAX({t['time_column']}) AS d FROM {t['physical']}", user_token)
    return dt.date.fromisoformat(str(rows[0]["d"])[:10])


def baseline_sql(layer: SemanticLayer, metric: str, trigger_event: str, as_of: dt.date,
                 days: int, filters: dict[str, Any] | None = None) -> str:
    m = layer.get_metric(metric)
    t = layer.tables["events"]
    ev, dcol, uid = t["physical"], t["time_column"], t["user_column"]
    start = as_of - dt.timedelta(days=days - 1)
    pre_start = start - dt.timedelta(days=days)
    pre_end = start - dt.timedelta(days=1)
    cur = f"e.{dcol} BETWEEN DATE'{start}' AND DATE'{as_of}'"
    pre = f"e.{dcol} BETWEEN DATE'{pre_start}' AND DATE'{pre_end}'"
    filt = "".join(f" AND {c}" for c in layer._filter_clauses(filters))
    return f"""WITH elig AS (
  SELECT {uid} AS user_id FROM {ev}
  WHERE event_name = {quote(trigger_event)} AND {dcol} BETWEEN DATE'{start}' AND DATE'{as_of}'{filt}
  GROUP BY {uid}
),
u AS (
  SELECT el.user_id,
         COALESCE({layer.user_level_expr(m, cur)}, 0) AS y,
         COALESCE({layer.user_level_expr(m, pre)}, 0) AS x
  FROM elig el LEFT JOIN {ev} e
    ON e.{uid} = el.user_id AND e.{dcol} BETWEEN DATE'{pre_start}' AND DATE'{as_of}'
  GROUP BY el.user_id
)
SELECT COUNT(*) AS users, AVG(y) AS mean, STDDEV_SAMP(y) AS std, CORR(x, y) AS rho
FROM u"""


def metric_baseline(layer: SemanticLayer, backend, metric: str, trigger_event: str = "app_open",
                    days: int = 28, as_of: str | None = None, filters: dict[str, Any] | None = None,
                    user_token: str | None = None) -> dict:
    if not 1 <= days <= 90:
        raise SemanticError("days must be between 1 and 90")
    m = layer.get_metric(metric)
    if m.type != "simple":
        raise SemanticError(
            f"'{metric}' is a ratio of totals; experiments randomize users, so use a user-level "
            f"metric such as '{m.numerator}' (per eligible user)."
        )
    end = dt.date.fromisoformat(as_of) if as_of else latest_date(layer, backend, user_token)
    row = backend.query(baseline_sql(layer, metric, trigger_event, end, days, filters), user_token)[0]
    users = int(row["users"] or 0)
    if users < 100:
        raise SemanticError(f"Only {users} eligible users in that window/segment; widen it.")
    rho = row["rho"]
    return {
        "metric": metric,
        "metric_type": "binary" if m.agg == "count_distinct" else "continuous",
        "trigger_event": trigger_event,
        "filters": filters or {},
        "window": {"start": str(end - dt.timedelta(days=days - 1)), "end": str(end), "days": days},
        "eligible_users": users,
        "mean": row["mean"],
        "std": row["std"],
        "cuped_rho": rho if rho is not None else 0.0,
        "cuped_variance_reduction": (rho or 0.0) ** 2,
    }
