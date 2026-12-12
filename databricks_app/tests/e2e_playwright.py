"""End-to-end browser test with screenshots for the story UI.

Start the app (streamlit run app.py), then:
    pip install playwright && playwright install chromium
    APP_URL=http://localhost:8501 python tests/e2e_playwright.py
Screenshots go to ./screenshots (override with SHOTS_DIR).
"""

import os
import re
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("APP_URL", "http://localhost:8501")
S = os.environ.get("SHOTS_DIR", "screenshots") + "/"
os.makedirs(S, exist_ok=True)
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name, detail)


def settle(pg, ms=2200):
    pg.wait_for_timeout(400)
    pg.wait_for_function("() => !document.body.innerText.includes('Running...')", timeout=90000)
    pg.wait_for_timeout(ms)


def side(pg):
    return pg.locator('section[data-testid="stSidebar"]')


def seg(pg, text):
    side(pg).locator('[data-testid="stButtonGroup"] button').filter(
        has_text=re.compile("^" + re.escape(text) + "$")).first.click()
    settle(pg)


def nav(pg, text):
    side(pg).locator('[data-testid="stRadioOption"]').filter(has_text=text).first.click()
    settle(pg, 3000)


def typein(pg, label, value, submit="enter"):
    box = side(pg).get_by_label(label, exact=True)
    box.click()
    pg.keyboard.press("Control+A")
    pg.keyboard.type(str(value))
    if submit == "enter":
        pg.keyboard.press("Enter")
        settle(pg)


def calculate(pg):
    side(pg).get_by_role("button", name="Calculate").click()
    settle(pg)


def kpis(pg):
    return pg.evaluate("() => Object.fromEntries([...document.querySelectorAll('.kpi')]"
                       ".map(k => [k.dataset.kpi, k.querySelector('.value').innerText]))")


def no_main_scroll(pg):
    return pg.evaluate("() => { const m = document.querySelector('[data-testid=\"stMain\"]');"
                       " return m.scrollHeight <= m.clientHeight + 2; }")


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 860})
    console = []
    pg.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
    pg.goto(URL)
    pg.wait_for_selector(".kpis", timeout=90000)
    settle(pg, 3000)
    pg.screenshot(path=S + "01_ab_default.png")
    check("default: 57,763 per group", kpis(pg).get("Control") == "57,763", kpis(pg))
    check("default: 12 days", kpis(pg).get("Duration") == "12 days")
    check("one screen at 1440x860 (no main scroll)", no_main_scroll(pg))

    typein(pg, "Users / day", 50000, submit=None)
    calculate(pg)
    check("50k users/day + Calculate -> 3 days", kpis(pg).get("Duration") == "3 days", kpis(pg))
    typein(pg, "Users / day", 5000)
    check("5k users/day + Enter -> 24 days", kpis(pg).get("Duration") == "24 days", kpis(pg))
    typein(pg, "Users / day", 10000)

    seg(pg, "Power")
    seg(pg, "Traffic × days")
    typein(pg, "Test length (days)", 7)
    check("power after 7 days shown", kpis(pg).get("Power", "").endswith("%"), kpis(pg))
    pg.screenshot(path=S + "02_power.png")

    seg(pg, "MDE")
    typein(pg, "Test length (days)", 21)
    check("MDE over 21 days is +0.37 pp", kpis(pg).get("Detectable change") == "+0.37 pp", kpis(pg))
    check("MDE view fits one screen", no_main_scroll(pg))
    pg.screenshot(path=S + "03_mde.png")

    seg(pg, "Sample size")
    seg(pg, "Average (mean)")
    seg(pg, "> Greater")
    seg(pg, "Absolute")
    typein(pg, "Control mean", 0)
    typein(pg, "Std. deviation", 1)
    typein(pg, "Change (units)", 0.5)
    check("means one-sided d = 0.5 -> 51 per group (G*Power)", kpis(pg).get("Control") == "51", kpis(pg))
    pg.screenshot(path=S + "04_means.png")

    nav(pg, "Paired")
    seg(pg, "Paired mean")
    typein(pg, "SD of differences", 1)
    typein(pg, "Mean difference", 0.5)
    check("paired d = 0.5 -> 34 pairs (G*Power)", kpis(pg).get("Users needed") == "34", kpis(pg))
    pg.screenshot(path=S + "05_paired.png")

    nav(pg, "Multi-group")
    typein(pg, "Expected mean per group", "0, 0.30619, 0.61237")
    typein(pg, "Common std. deviation", 1)
    check("ANOVA f = 0.25, k = 3 -> 159 total (G*Power)", kpis(pg).get("Total users") == "159", kpis(pg))
    check("multi-group fits one screen", no_main_scroll(pg))
    pg.screenshot(path=S + "06_multi.png")

    nav(pg, "Methods")
    pg.screenshot(path=S + "07_methods.png")
    check("methods view renders", pg.locator(".mcard").count() == 9)

    check("no Streamlit exceptions", pg.locator('[data-testid="stException"]').count() == 0)
    app_errors = [c for c in console if "fonts.g" not in c and "ERR_TUNNEL" not in c and "metrics" not in c.lower()]
    check("no browser console errors", not app_errors, app_errors[:3])
    b.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
