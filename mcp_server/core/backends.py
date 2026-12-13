"""Query backends. Both take Databricks-dialect SQL and return list[dict].

* DuckDBBackend      - in-process demo with synthetic data; no warehouse needed.
* DatabricksBackend  - Databricks SQL warehouse via databricks-sql-connector.
"""

from __future__ import annotations

import datetime as dt
import decimal
import logging
import os
import time
from typing import Any, Protocol

import sqlglot

log = logging.getLogger("pa_mcp")


class Backend(Protocol):
    name: str

    def query(self, sql: str, user_token: str | None = None) -> list[dict[str, Any]]: ...


def _clean(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, float) and v != v:  # NaN
        return None
    return v


class DuckDBBackend:
    name = "duckdb-demo"

    def __init__(self, catalog: str = "demo", schema: str = "product", seed: int = 7):
        import duckdb

        from .demo_data import load_into_duckdb

        self.con = duckdb.connect()
        self.con.execute(f"ATTACH ':memory:' AS {catalog}")
        self.con.execute(f"CREATE SCHEMA {catalog}.{schema}")
        t0 = time.time()
        load_into_duckdb(self.con, catalog, schema, seed=seed)
        log.info("demo data loaded in %.1fs", time.time() - t0)

    def query(self, sql: str, user_token: str | None = None) -> list[dict[str, Any]]:
        duck_sql = sqlglot.transpile(sql, read="databricks", write="duckdb")[0]
        cur = self.con.cursor()
        cur.execute(duck_sql)
        cols = [d[0] for d in cur.description]
        return [{c: _clean(v) for c, v in zip(cols, row)} for row in cur.fetchall()]


class DatabricksBackend:
    """Runs on a SQL warehouse.

    Auth, in order:
      1. user_token (on-behalf-of-user: Databricks Apps forwards the caller's
         token in x-forwarded-access-token when user authorization is enabled),
         so Unity Catalog permissions are enforced per user;
      2. the app's service principal / your CLI profile via databricks-sdk Config.
    """

    name = "databricks"

    def __init__(self, warehouse_id: str | None = None):
        from databricks.sdk.core import Config

        self.cfg = Config()
        self.warehouse_id = warehouse_id or os.environ["DATABRICKS_WAREHOUSE_ID"]
        self.host = self.cfg.host.replace("https://", "").rstrip("/")
        self.http_path = f"/sql/1.0/warehouses/{self.warehouse_id}"

    def _connect(self, user_token: str | None):
        from databricks import sql

        if user_token:
            return sql.connect(server_hostname=self.host, http_path=self.http_path, access_token=user_token)
        return sql.connect(
            server_hostname=self.host, http_path=self.http_path, credentials_provider=lambda: self.cfg.authenticate
        )

    def query(self, sql: str, user_token: str | None = None) -> list[dict[str, Any]]:
        with self._connect(user_token) as conn, conn.cursor() as cur:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            return [{c: _clean(v) for c, v in zip(cols, row)} for row in cur.fetchall()]


def make_backend() -> tuple[Backend, str, str]:
    """Returns (backend, catalog, schema) from env vars."""
    kind = os.environ.get("PA_MCP_BACKEND", "duckdb").lower()
    if kind == "databricks":
        catalog = os.environ.get("PA_CATALOG", "main")
        schema = os.environ.get("PA_SCHEMA", "product_analytics")
        return DatabricksBackend(), catalog, schema
    catalog, schema = "demo", "product"
    return DuckDBBackend(catalog, schema), catalog, schema
