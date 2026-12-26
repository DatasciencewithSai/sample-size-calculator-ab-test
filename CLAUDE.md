# CLAUDE.md

Tools for planning A/B tests: sample size, power, MDE and duration. Test analysis (z-tests, mSPRT,
CUPED estimates, scorecards) lives in the sister repo `experimentation_ab_testing`, not here.

## Layout
- `databricks_app/`: Streamlit app "Experiment Power Studio". Databricks App `sample-size-calculator`.
- `mcp_server/`: MCP server that lets Claude plan tests. Databricks App `mcp-experiment-design`.
- Root `app.py` + `calculator.py`: the original Dash calculator, proportions only. Not deployed by CI.
  An identical copy is in `experimentation_ab_testing/apps/sample_size_calculator/`.

Each has its own `requirements.txt`; use a separate venv per folder. Read the folder's README first.

## Commands
- Streamlit app, from `databricks_app/`: `pip install -r requirements.txt pytest`, then
  `streamlit run app.py`; tests: `python -m pytest -q tests/test_power_core.py tests/test_app.py`
- MCP server, from `mcp_server/`: `pip install -r requirements-dev.txt`, then `python server.py`
  (stdio); tests: `python -m pytest -q`
- Dash app, from the root: `pip install -r requirements.txt`, then `python app.py`

## Power engine
- `databricks_app/power_core.py` is the source. After changing it, run
  `cp databricks_app/power_core.py mcp_server/core/power_core.py`; a test fails if the two differ.
- Power numbers come from `statsmodels`. Don't hand-write power formulas.
- Effects are treatment minus control, in metric units (0.01 = 1 percentage point).
- `ratio` is n_treatment / n_control. CUPED is `var_factor = 1 - rho^2`.
- Several treatment arms use Bonferroni: alpha / number of treatment arms.
- Check changes to the math against a reference value (G*Power, Cohen's tables, statsmodels) in tests.

## Metrics
- `mcp_server/config/semantic_layer.yaml` holds the governed metric definitions. Change metrics there,
  not in ad hoc SQL.
- The default backend is DuckDB with synthetic data; `PA_MCP_BACKEND=databricks` uses a SQL warehouse.

## Workflow
- Work on a feature branch. A push to `main` that touches `databricks_app/` or `mcp_server/` triggers
  a deploy of that app; changing `databricks_app/power_core.py` triggers both.
- CI tests pull requests for `mcp_server/` and `power_core.py` only. Run the Streamlit app's tests
  yourself before merging.
- This repo is public. Never commit tokens, workspace URLs, or company data, metrics or table names.
