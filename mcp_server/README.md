# Experiment Design MCP server (Databricks App)

An MCP server that lets Claude plan A/B tests with the **same power engine as Experiment Power
Studio** (`databricks_app/power_core.py`), plus historical baselines and traffic from the warehouse.

> "How many weeks would a paywall test need to detect a 10% lift in purchase conversion?"

Claude calls `get_metric_baseline` (rate, std, eligible users, CUPED ρ from history), then
`estimate_duration` (detectable lift week by week), and answers with your numbers.

## How it fits the repo

```
databricks_app/     Streamlit calculator      → Databricks App "sample-size-calculator"
mcp_server/         MCP server for Claude     → Databricks App "mcp-experiment-design"
  core/power_core.py   copy of databricks_app/power_core.py (a test fails if they drift)
  core/power.py        adapter: metric type, lift %, variants, CUPED → power_core.Design
```

| File | Role |
|---|---|
| `server.py` | MCP layer: tools, resources, prompts, transport, audit log |
| `core/power.py` + `core/power_core.py` | Sample size / MDE (statsmodels engine shared with the calculator) |
| `core/baselines.py` | Historical baselines and traffic, computed in SQL |
| `core/semantic.py` + `config/semantic_layer.yaml` | Governed metric definitions → SQL |
| `core/backends.py` | DuckDB demo data, or a Databricks SQL warehouse |
| `notebooks/01_seed_demo_tables.py` | Writes demo tables to Unity Catalog (for the warehouse backend) |
| `scripts/smoke_http.py` | Calls a running server over HTTP (local or deployed) |
| `tests/` | Engine parity with the calculator + full MCP protocol round trip |

**Tools:** `list_metrics`, `get_metric_baseline`, `calculate_sample_size`, `calculate_mde`,
`estimate_duration` · **Resources:** `methodology://sample-size`, `semantic://metrics` ·
**Prompts:** `plan_experiment`, `is_this_test_worth_running`

If you change `databricks_app/power_core.py`, copy it here too:
`cp databricks_app/power_core.py mcp_server/core/power_core.py`

## Run and test locally

```bash
cd mcp_server
pip install -r requirements-dev.txt
python -m pytest -q
npx @modelcontextprotocol/inspector python server.py     # watch the JSON-RPC messages
claude mcp add experiment-design -- python "$PWD/server.py"   # use it from Claude Code (stdio)
```

## Deploy (same pattern as databricks_app/)

Git-backed Databricks App: branch `main`, source code path `mcp_server`.

1. **Create the app once:** *Compute → Apps → Create app → Create a custom app*, name
   `mcp-experiment-design`. The `mcp-` prefix lets AI Playground recognize it as an MCP server.
   Under Git repository, use this repo.
2. **Deploy:** on the app page, *Deploy* from Git, branch `main`, source code path `mcp_server`.
   `.github/workflows/deploy-mcp-server.yml` does this on every push to `main` that touches
   `mcp_server/`, once the `DATABRICKS_HOST` and `DATABRICKS_TOKEN` repository secrets are set
   (the same secrets the calculator's workflow needs).
3. **Check:** open `https://<app-url>/health` while signed in → `{"status": "ok"}`.

`app.yaml` starts on the built-in demo data (`PA_MCP_BACKEND=duckdb`). To use Unity Catalog tables:
run `notebooks/01_seed_demo_tables` (or point `config/semantic_layer.yaml` at real tables), attach a
SQL warehouse resource with key `sql-warehouse`, uncomment `DATABRICKS_WAREHOUSE_ID` in `app.yaml`,
set `PA_MCP_BACKEND=databricks`, and grant the app's service principal `SELECT` on the schema.

## Connect Claude

**Claude Code** (quickest):

```bash
TOKEN=$(databricks auth token --host https://<workspace-url> | jq -r .access_token)
claude mcp add --transport http experiment-design https://<app-url>/mcp \
  --header "Authorization: Bearer $TOKEN"
```

The token is a short-lived OAuth token (about an hour); re-run both commands to refresh it.

**Claude Desktop / claude.ai:** *Settings → Connectors → Add custom connector*, URL
`https://<app-url>/mcp`, plus the client ID of a Databricks OAuth app connection that an account
admin creates with redirect URLs `https://claude.ai/api/mcp/auth_callback` and
`https://claude.com/api/mcp/auth_callback`. This is the path for stakeholders at work.

**Smoke test from a terminal:**

```bash
TOKEN=$TOKEN python scripts/smoke_http.py https://<app-url>/mcp
```
