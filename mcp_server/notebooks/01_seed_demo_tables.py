# Databricks notebook source
# MAGIC %md
# MAGIC # Seed demo tables for the experiment-design MCP server
# MAGIC
# MAGIC Writes the synthetic `events`, `experiment_assignments` and `experiments` tables to
# MAGIC Unity Catalog so the deployed app can query real tables through a SQL warehouse.
# MAGIC Run this once from the Git folder (it imports `core/` from the repo).
# MAGIC
# MAGIC **Personal workspace only.** At work, skip this and point `config/semantic_layer.yaml`
# MAGIC at your real gold tables instead.

# COMMAND ----------

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "product_analytics")
catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath(".."))  # mcp_server/, so `core` is importable
from core.demo_data import generate

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{schema}")
for name, pdf in generate(seed=7).items():
    (spark.createDataFrame(pdf)
          .write.mode("overwrite").option("overwriteSchema", "true")
          .saveAsTable(f"{catalog}.{schema}.{name}"))
    print(f"{catalog}.{schema}.{name}: {len(pdf):,} rows")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Let the app read the tables
# MAGIC After creating the app, copy its service principal's **application ID** from the app's
# MAGIC Authorization tab and run the grants below (replace the placeholder).

# COMMAND ----------

app_sp = "<app-service-principal-application-id>"
if not app_sp.startswith("<"):
    for stmt in [
        f"GRANT USE CATALOG ON CATALOG {catalog} TO `{app_sp}`",
        f"GRANT USE SCHEMA ON SCHEMA {catalog}.{schema} TO `{app_sp}`",
        f"GRANT SELECT ON SCHEMA {catalog}.{schema} TO `{app_sp}`",
    ]:
        spark.sql(stmt)
        print(stmt)
