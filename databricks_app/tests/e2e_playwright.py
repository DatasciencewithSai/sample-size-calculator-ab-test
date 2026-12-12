"""End-to-end browser test with screenshots. Start the app (streamlit run app.py), then:
    pip install playwright && playwright install chromium
    APP_URL=http://localhost:8501 python tests/e2e_playwright.py
"""
import re, sys
from playwright.sync_api import sync_playwright, expect
import os
URL = os.environ.get("APP_URL", "http://localhost:8501"); S = os.environ.get("SHOTS_DIR", "screenshots") + "/"; os.makedirs(S, exist_ok=True)
results = []

def check(name, cond, detail=""):
    results.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail)

def panel(pg):
    return pg.locator('[role="tabpanel"]:visible').first

def metric(pg, label):
    vals = panel(pg).evaluate("""el => Object.fromEntries([...el.querySelectorAll('[data-testid="stMetric"]')]
        .map(m => [m.querySelector('[data-testid="stMetricLabel"]').innerText.trim(),
                   m.querySelector('[data-testid="stMetricValue"]').innerText.trim()]))""")
    return vals.get(label, f"<missing: {list(vals)}>")

def settle(pg, ms=1200):
    pg.wait_for_timeout(300)
    pg.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')?.innerText?.includes('Running')", timeout=60000)
    pg.wait_for_timeout(ms)

def typein(pg, label, value, enter=False):
    box = panel(pg).get_by_label(label, exact=True)
    box.click(); pg.keyboard.press("Control+A"); pg.keyboard.type(str(value))
    if enter: pg.keyboard.press("Enter")

def calculate(pg):
    panel(pg).get_by_role("button", name="Calculate").click(); settle(pg)

def radio(pg, text):
    panel(pg).locator('label').filter(has_text=re.compile("^" + re.escape(text) + "$")).first.click(); settle(pg)

def errors_on_page(pg):
    return pg.locator('[data-testid="stException"]').count()

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 2600})
    console = []
    pg.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
    pg.goto(URL); pg.wait_for_selector("text=Total users", timeout=60000); settle(pg, 2500)
    pg.screenshot(path=S + "01_default.png", full_page=True)
    check("default duration 12 days", metric(pg, "Duration") == "12 days", metric(pg, "Duration"))
    check("default control 57,763", metric(pg, "Control") == "57,763", metric(pg, "Control"))

    # 1. the reported bug: type a new daily volume, click Calculate
    typein(pg, "Eligible users per day", 50000)
    pg.screenshot(path=S + "02_typed_before_calculate.png", full_page=False)
    calculate(pg)
    check("typed 50,000 + Calculate -> 3 days", metric(pg, "Duration") == "3 days", metric(pg, "Duration"))
    typein(pg, "Eligible users per day", 5000, enter=True); settle(pg)
    check("typed 5,000 + Enter -> 24 days", metric(pg, "Duration") == "24 days", metric(pg, "Duration"))
    typein(pg, "Share of eligible traffic in the test (%)", 50); calculate(pg)
    check("50% exposure doubles to 47 days", metric(pg, "Duration") == "47 days", metric(pg, "Duration"))
    pg.screenshot(path=S + "03_after_traffic_change.png", full_page=False)
    typein(pg, "Eligible users per day", 10000); typein(pg, "Share of eligible traffic in the test (%)", 100); calculate(pg)

    # 2. means, one-sided, unequal allocation, 2 treatments
    radio(pg, "Mean (continuous)"); radio(pg, "One-sided: treatment > control"); radio(pg, "Absolute")
    typein(pg, "Control mean", 0); typein(pg, "Standard deviation (per user)", 1)
    typein(pg, "Effect, absolute (metric units, signed)", 0.5); calculate(pg)
    check("means one-sided d=0.5 -> 51 per group (G*Power)", metric(pg, "Control") == "51", metric(pg, "Control"))
    typein(pg, "Treatment groups (each compared with control)", 2)
    typein(pg, "Allocation ratio (each treatment ÷ control)", 2); calculate(pg)
    c, t, tot = (int(metric(pg, k).replace(",", "")) for k in ("Control", "Each treatment", "Total users"))
    check("2 treatments, ratio 2: total = c + 2t, t = 2c", tot == c + 2 * t and t == 2 * c, f"{c},{t},{tot}")
    panel(pg).get_by_text("Sensitivity: total users and days by effect and power").click(); settle(pg)
    pg.screenshot(path=S + "04_means_onesided_multiarm.png", full_page=True)

    # 3. back to proportions, solve MDE from traffic x days
    pg.goto(URL); pg.wait_for_selector("text=Total users", timeout=60000); settle(pg, 2000)
    radio(pg, "Minimum detectable effect"); radio(pg, "Daily traffic × test length")
    typein(pg, "Test length (days)", 21); calculate(pg)
    mde = metric(pg, "MDE (absolute)")
    check("MDE from 21 days traffic is positive pp", mde.startswith("+") and "pp" in mde, mde)
    check("duration shows 21 days", metric(pg, "Duration") == "21 days", metric(pg, "Duration"))
    pg.screenshot(path=S + "05_mde_from_traffic.png", full_page=True)

    # 4. solve power
    radio(pg, "Power"); radio(pg, "Per-group sample size")
    typein(pg, "Control group size", 57763); calculate(pg)
    pwr = metric(pg, "Power")
    check("power at 57,763/group ≈ 80%", pwr in ("80.0%",), pwr)
    pg.screenshot(path=S + "06_solve_power.png", full_page=True)

    # 5. non-inferiority
    pg.goto(URL); pg.wait_for_selector("text=Total users", timeout=60000); settle(pg, 2000)
    radio(pg, "Non-inferiority"); radio(pg, "Absolute")
    typein(pg, "Effect, absolute (pp, signed)", 0); typein(pg, "Non-inferiority margin (pp)", 1)
    typein(pg, "Significance level α", 0.025); typein(pg, "Target power (1 − β)", 0.9); calculate(pg)
    check("NI p=10%, margin 1pp, α .025, power .9 ≈ 18,914", abs(int(metric(pg, "Control").replace(",", "")) - 18914) <= 2,
          metric(pg, "Control"))
    pg.screenshot(path=S + "07_non_inferiority.png", full_page=True)

    # 6. one-group tab: paired
    pg.get_by_role("tab", name="One group (paired / vs. benchmark)").click(); settle(pg)
    radio(pg, "Mean (paired / one-sample)")
    typein(pg, "SD of the paired differences", 1); typein(pg, "Expected mean difference", 0.5); calculate(pg)
    check("paired d=0.5 -> 34 pairs (G*Power)", metric(pg, "Pairs / users") == "34", metric(pg, "Pairs / users"))
    pg.screenshot(path=S + "08_paired.png", full_page=True)

    # 7. 3+ groups: ANOVA and chi-square
    pg.get_by_role("tab", name="3+ groups (ANOVA / χ²)").click(); settle(pg)
    typein(pg, "Expected mean per group, comma-separated", "0, 0.30619, 0.61237")
    typein(pg, "Common standard deviation", 1); calculate(pg)
    check("ANOVA f=.25, k=3 -> 159 total (G*Power)", metric(pg, "Total users") == "159", metric(pg, "Total users"))
    pg.screenshot(path=S + "09_anova.png", full_page=True)
    panel(pg).get_by_text("Proportion — χ² test, 2 × k table (GofChisquarePower)").click(); settle(pg)
    typein(pg, "Expected conversion rate per group (%), comma-separated", "10, 10.5, 11, 11.5"); calculate(pg)
    check("chi-square 4 groups renders", metric(pg, "Total users") != "", metric(pg, "Total users"))
    pg.screenshot(path=S + "10_chisq.png", full_page=True)

    # 8. methods tab + mobile width
    pg.get_by_role("tab", name="Methods").click(); settle(pg)
    pg.screenshot(path=S + "11_methods.png", full_page=True)
    pg.set_viewport_size({"width": 400, "height": 900}); pg.goto(URL); pg.wait_for_selector("text=Total users", timeout=60000); settle(pg, 2500)
    pg.screenshot(path=S + "12_mobile.png", full_page=True)

    check("no Streamlit exceptions on page", errors_on_page(pg) == 0)
    check("no browser console errors", not [c for c in console if "data.streamlit.io" not in c and "403" not in c], console[:3])
    b.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
