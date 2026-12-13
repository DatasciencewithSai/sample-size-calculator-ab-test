"""Semantic layer: loads metric/dimension definitions and compiles governed SQL.

All SQL here is written in the Databricks SQL dialect. Backends transpile it
(via sqlglot) when they speak another dialect, e.g. DuckDB for the local demo.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

GRAINS = {"day", "week", "month", "quarter"}


class SemanticError(ValueError):
    """Raised for bad metric/dimension/filter input. Message is shown to the model."""


@dataclass
class Metric:
    name: str
    label: str
    description: str
    type: str  # simple | ratio
    table: str | None = None
    agg: str | None = None  # count | count_distinct | sum
    column: str | None = None
    filter: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    format: str | None = None
    owner: str | None = None
    caveats: str | None = None

    def public(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class SemanticLayer:
    tables: dict[str, dict[str, Any]]
    dimensions: dict[str, dict[str, Any]]
    metrics: dict[str, Metric]
    guardrails: dict[str, Any] = field(default_factory=dict)
    raw_yaml: str = ""

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, path: str | Path, catalog: str, schema: str) -> "SemanticLayer":
        text = Path(path).read_text()
        doc = yaml.safe_load(text)
        tables = doc["tables"]
        for t in tables.values():
            t["physical"] = t["physical"].format(catalog=catalog, schema=schema)
        metrics = {m["name"]: Metric(**m) for m in doc["metrics"]}
        layer = cls(tables, doc.get("dimensions", {}), metrics, doc.get("guardrails", {}), text)
        layer._validate()
        return layer

    def _validate(self) -> None:
        for m in self.metrics.values():
            if m.type == "simple":
                if m.table not in self.tables:
                    raise SemanticError(f"metric {m.name}: unknown table {m.table}")
                if m.agg not in {"count", "count_distinct", "sum"}:
                    raise SemanticError(f"metric {m.name}: unsupported agg {m.agg}")
            elif m.type == "ratio":
                for part in (m.numerator, m.denominator):
                    if part not in self.metrics or self.metrics[part].type != "simple":
                        raise SemanticError(f"metric {m.name}: {part} must be a simple metric")
            else:
                raise SemanticError(f"metric {m.name}: unknown type {m.type}")

    # --------------------------------------------------------------- helpers
    def physical(self, logical: str) -> str:
        return self.tables[logical]["physical"]

    def allowed_tables(self) -> set[str]:
        return {t["physical"].lower() for t in self.tables.values()}

    def get_metric(self, name: str) -> Metric:
        if name not in self.metrics:
            import difflib

            close = difflib.get_close_matches(name.lower(), list(self.metrics), n=3, cutoff=0.5)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise SemanticError(f"Unknown metric '{name}'.{hint} Call list_metrics to see options.")
        return self.metrics[name]

    def _base_table(self, metric: Metric) -> str:
        if metric.type == "simple":
            return metric.table  # type: ignore[return-value]
        return self.metrics[metric.numerator].table  # type: ignore[index,return-value]

    # ----------------------------------------------------------- expressions
    def agg_expr(self, metric: Metric) -> str:
        """Aggregate SQL expression for a metric over event rows."""
        if metric.type == "ratio":
            num = self.agg_expr(self.metrics[metric.numerator])  # type: ignore[index]
            den = self.agg_expr(self.metrics[metric.denominator])  # type: ignore[index]
            return f"CAST({num} AS DOUBLE) / NULLIF({den}, 0)"
        cond = metric.filter or "TRUE"
        if metric.agg == "count_distinct":
            return f"COUNT(DISTINCT CASE WHEN {cond} THEN {metric.column} END)"
        if metric.agg == "count":
            return f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END)"
        return f"COALESCE(SUM(CASE WHEN {cond} THEN {metric.column} END), 0)"

    def user_level_expr(self, metric: Metric, window_cond: str) -> str:
        """Per-user aggregate within a time window (used by experiment readouts).

        count_distinct -> 0/1 indicator, count -> event count, sum -> total.
        """
        if metric.type != "simple":
            raise SemanticError(
                f"'{metric.name}' is a ratio metric. Experiment readouts need a user-level "
                f"metric; use its numerator '{metric.numerator}' (analysed per randomized user)."
            )
        cond = f"({window_cond}) AND ({metric.filter or 'TRUE'})"
        if metric.agg == "count_distinct":
            return f"MAX(CASE WHEN {cond} THEN 1 ELSE 0 END)"
        if metric.agg == "count":
            return f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END)"
        return f"SUM(CASE WHEN {cond} THEN COALESCE({metric.column}, 0) ELSE 0 END)"

    # -------------------------------------------------------------- compile
    def compile_metric_query(
        self,
        metrics: list[str],
        start_date: str,
        end_date: str,
        grain: str | None = "day",
        group_by: list[str] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> str:
        if not metrics:
            raise SemanticError("Provide at least one metric.")
        ms = [self.get_metric(m) for m in metrics]
        tables = {self._base_table(m) for m in ms}
        if len(tables) > 1:
            raise SemanticError("Metrics must share a base table in one query; split the call.")
        table = tables.pop()
        tcfg = self.tables[table]
        start, end = parse_date_range(start_date, end_date, self.guardrails.get("max_date_range_days", 400))

        group_by = group_by or []
        select, groups = [], []
        if grain:
            if grain not in GRAINS:
                raise SemanticError(f"grain must be one of {sorted(GRAINS)} or null")
            select.append(f"CAST(DATE_TRUNC('{grain.upper()}', {tcfg['time_column']}) AS DATE) AS period")
            groups.append("period")
        for d in group_by:
            select.append(f"{self._dim_expr(d)} AS {d}")
            groups.append(d)
        for m in ms:
            select.append(f"{self.agg_expr(m)} AS {m.name}")

        where = [f"{tcfg['time_column']} BETWEEN DATE'{start}' AND DATE'{end}'"]
        where += self._filter_clauses(filters)

        sql = f"SELECT {', '.join(select)}\nFROM {tcfg['physical']}\nWHERE {' AND '.join(where)}"
        if groups:
            sql += f"\nGROUP BY {', '.join(groups)}\nORDER BY {', '.join(groups)}"
        return sql

    def compile_funnel(
        self,
        steps: list[str],
        start_date: str,
        end_date: str,
        window_days: int = 7,
        group_by: str | None = None,
        filters: dict[str, Any] | None = None,
    ) -> str:
        if not 2 <= len(steps) <= 8:
            raise SemanticError("A funnel needs between 2 and 8 steps.")
        if not 1 <= window_days <= 90:
            raise SemanticError("window_days must be between 1 and 90.")
        t = self.tables["events"]
        ev, ts, uid = t["physical"], t["timestamp_column"], t["user_column"]
        start, end = parse_date_range(start_date, end_date, self.guardrails.get("max_date_range_days", 400))
        extra = " AND ".join(self._filter_clauses(filters, prefix="e."))
        extra = f" AND {extra}" if extra else ""
        dim_sel = f", ANY_VALUE(e.{self._dim_expr(group_by)}) AS dim" if group_by else ""

        ctes = [
            f"s1 AS (SELECT e.{uid} AS user_id, MIN(e.{ts}) AS t1{dim_sel} FROM {ev} e "
            f"WHERE e.event_name = {quote(steps[0])} AND e.{t['time_column']} BETWEEN DATE'{start}' AND DATE'{end}'"
            f"{extra} GROUP BY e.{uid})"
        ]
        for i, step in enumerate(steps[1:], start=2):
            ctes.append(
                f"s{i} AS (SELECT p.user_id, p.t1, MIN(e.{ts}) AS t{i} FROM s{i-1} p JOIN {ev} e "
                f"ON e.{uid} = p.user_id AND e.event_name = {quote(step)} "
                f"AND e.{ts} >= p.t{i-1} AND e.{ts} <= p.t1 + INTERVAL {window_days} DAYS "
                f"GROUP BY p.user_id, p.t1)"
            )
        counts = ", ".join(f"COUNT(s{i}.user_id) AS step_{i}" for i in range(1, len(steps) + 1))
        joins = " ".join(f"LEFT JOIN s{i} ON s{i}.user_id = s1.user_id" for i in range(2, len(steps) + 1))
        dim_col = "s1.dim AS " + group_by + ", " if group_by else ""
        sql = f"WITH {', '.join(ctes)}\nSELECT {dim_col}{counts}\nFROM s1 {joins}"
        if group_by:
            sql += f"\nGROUP BY s1.dim ORDER BY step_1 DESC"
        return sql

    def compile_retention(
        self,
        cohort_event: str,
        return_event: str,
        start_date: str,
        end_date: str,
        periods: int = 8,
        period: str = "week",
    ) -> str:
        days = {"day": 1, "week": 7, "month": 30}.get(period)
        if days is None:
            raise SemanticError("period must be day, week or month")
        if not 1 <= periods <= 26:
            raise SemanticError("periods must be between 1 and 26")
        t = self.tables["events"]
        ev, dcol, uid = t["physical"], t["time_column"], t["user_column"]
        start, end = parse_date_range(start_date, end_date, self.guardrails.get("max_date_range_days", 400))
        return f"""WITH cohort AS (
  SELECT {uid} AS user_id, MIN({dcol}) AS cohort_date
  FROM {ev} WHERE event_name = {quote(cohort_event)} AND {dcol} BETWEEN DATE'{start}' AND DATE'{end}'
  GROUP BY {uid}
),
activity AS (
  SELECT DISTINCT {uid} AS user_id, {dcol} AS activity_date
  FROM {ev} WHERE event_name = {quote(return_event)} AND {dcol} >= DATE'{start}'
),
joined AS (
  SELECT c.user_id, CAST(DATE_TRUNC('{period.upper()}', c.cohort_date) AS DATE) AS cohort_period,
         CAST(FLOOR(DATEDIFF(a.activity_date, c.cohort_date) / {days}) AS INT) AS period_n
  FROM cohort c JOIN activity a ON a.user_id = c.user_id AND a.activity_date >= c.cohort_date
),
sizes AS (
  SELECT CAST(DATE_TRUNC('{period.upper()}', cohort_date) AS DATE) AS cohort_period, COUNT(*) AS cohort_size
  FROM cohort GROUP BY 1
)
SELECT j.cohort_period, s.cohort_size, j.period_n, COUNT(DISTINCT j.user_id) AS retained_users
FROM joined j JOIN sizes s ON s.cohort_period = j.cohort_period
WHERE j.period_n BETWEEN 0 AND {periods}
GROUP BY j.cohort_period, s.cohort_size, j.period_n
ORDER BY j.cohort_period, j.period_n"""

    def compile_experiment_stats(
        self, experiment_id: str, metric: str, start_date: str, end_date: str, pre_period_days: int = 28
    ) -> str:
        """Per-variant sufficient statistics (n, Σy, Σy², Σx, Σx², Σxy).

        y = metric in [assignment, end], x = same metric in the pre-period.
        Pushing the math down to sufficient stats means the warehouse does the
        heavy lifting and only a few rows come back, however many users.
        """
        m = self.get_metric(metric)
        ev = self.tables["events"]
        a_tbl = self.physical("experiment_assignments")
        ts = ev["timestamp_column"]
        start, end = parse_date_range(start_date, end_date, 400)
        y_win = f"e.{ts} >= a.assigned_ts AND e.{ts} < DATE'{end}' + INTERVAL 1 DAYS"
        x_win = f"e.{ts} >= a.assigned_ts - INTERVAL {pre_period_days} DAYS AND e.{ts} < a.assigned_ts"
        return f"""WITH raw AS (
  SELECT user_id, variant, MIN(assigned_ts) AS assigned_ts
  FROM {a_tbl}
  WHERE experiment_id = {quote(experiment_id)}
    AND assigned_ts >= DATE'{start}' AND assigned_ts < DATE'{end}' + INTERVAL 1 DAYS
  GROUP BY user_id, variant
),
multi AS (SELECT user_id FROM raw GROUP BY user_id HAVING COUNT(*) > 1),
a AS (SELECT r.* FROM raw r LEFT ANTI JOIN multi m ON m.user_id = r.user_id),
u AS (
  SELECT a.user_id, a.variant,
         COALESCE({self.user_level_expr(m, y_win)}, 0) AS y,
         COALESCE({self.user_level_expr(m, x_win)}, 0) AS x
  FROM a LEFT JOIN {ev['physical']} e
    ON e.{ev['user_column']} = a.user_id
   AND e.{ts} >= a.assigned_ts - INTERVAL {pre_period_days} DAYS
   AND e.{ts} < DATE'{end}' + INTERVAL 1 DAYS
  GROUP BY a.user_id, a.variant
)
SELECT variant, COUNT(*) AS n,
       SUM(y) AS sy, SUM(y * y) AS syy, SUM(x) AS sx, SUM(x * x) AS sxx, SUM(x * y) AS sxy,
       (SELECT COUNT(*) FROM multi) AS multi_variant_users
FROM u GROUP BY variant ORDER BY variant"""

    # ---------------------------------------------------------------- utils
    def _dim_expr(self, name: str) -> str:
        if name not in self.dimensions:
            raise SemanticError(f"Unknown dimension '{name}'. Options: {', '.join(self.dimensions)}")
        return self.dimensions[name]["expr"]

    def _filter_clauses(self, filters: dict[str, Any] | None, prefix: str = "") -> list[str]:
        out = []
        for dim, val in (filters or {}).items():
            expr = prefix + self._dim_expr(dim)
            if isinstance(val, (list, tuple)):
                if not val:
                    raise SemanticError(f"Empty filter list for {dim}")
                out.append(f"{expr} IN ({', '.join(quote(v) for v in val)})")
            else:
                out.append(f"{expr} = {quote(val)}")
        return out


def quote(value: Any) -> str:
    """Single-quote a literal for SQL. Values only ever land in literal position."""
    s = str(value)
    if len(s) > 200:
        raise SemanticError("Filter value too long")
    if "\\" in s or "\x00" in s:
        # Backslash escaping differs between dialects; simplest safe rule is to refuse it.
        raise SemanticError("Filter values may not contain backslashes")
    return "'" + s.replace("'", "''") + "'"


def parse_date_range(start: str, end: str, max_days: int) -> tuple[dt.date, dt.date]:
    try:
        s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    except ValueError as exc:
        raise SemanticError(f"Dates must be YYYY-MM-DD: {exc}") from None
    if e < s:
        raise SemanticError("end_date is before start_date")
    if (e - s).days > max_days:
        raise SemanticError(f"Date range over {max_days} days; narrow it or use a coarser grain.")
    return s, e
