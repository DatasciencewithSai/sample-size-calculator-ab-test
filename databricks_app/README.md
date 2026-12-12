# Databricks App: A/B test sample size calculator

Streamlit version of the calculator, packaged for [Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/).

- Conversion-rate or continuous metrics; MDE as relative % or absolute
- α, power, one/two-sided, multiple treatments with optional Bonferroni
- Unequal allocation, optional CUPED variance reduction (1 − ρ²)
- Duration from daily eligible traffic; sample size vs. MDE curve

Deployed as a Git-backed Databricks App with `databricks_app` as the source code path.
Run locally: `pip install -r requirements.txt && streamlit run app.py`
