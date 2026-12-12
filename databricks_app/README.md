# Databricks App: experiment sample size & power calculator

Streamlit app for planning A/B tests, packaged for
[Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/). Every power number
comes from `statsmodels`.

## What it does

| Tab | Designs | statsmodels |
|---|---|---|
| Two groups (A/B, A/B/n) | Proportions: two-proportion z-test or arcsine (Cohen's h). Means: t-test or z-test | `power_proportions_2indep`, `NormalIndPower`, `TTestIndPower` |
| One group | Proportion vs. benchmark; paired / one-sample mean | `NormalIndPower(ratio=0)`, `TTestPower` |
| 3+ groups | One-way ANOVA (means); χ² 2 × k (proportions) | `FTestAnovaPower`, `GofChisquarePower` |

- Solve for **sample size**, **power** or **minimum detectable effect**
- Two-sided, one-sided larger, one-sided smaller; **non-inferiority** with a margin
- **Unequal allocation** (treatment ÷ control ratio), several treatments with Bonferroni α
- **CUPED** variance reduction (1 − ρ²)
- Sample size from per-group input or from **daily traffic × test length**
- Duration, power curves, sensitivity table (effect × power), CSV plan download

Inputs sit in a form: edit the numbers, then press **Calculate** (or Enter).

## Files

- `app.py` — Streamlit UI
- `power_core.py` — statsmodels-based power engine (solving = root-finding on statsmodels power)
- `tests/` — `test_power_core.py` (G*Power / Cohen reference values, agreement with
  `statsmodels.solve_power`, round trips) and `test_app.py` (headless UI tests for every mode)

## Run and test locally

```bash
pip install -r requirements.txt pytest
streamlit run app.py
python -m pytest -q
```

## Deploy

Git-backed Databricks App with branch `databricks-app` and source code path `databricks_app`.
After pushing, click **Deploy** on the app page to pick up the new commit.
