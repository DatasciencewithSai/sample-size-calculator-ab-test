"""Synthetic cross-platform product analytics data for the local demo.

Built so every tool has something real to find:
  * a funnel app_open -> paywall_view -> purchase
  * retention decay by signup cohort
  * paywall_copy_v2  - clean 50/50 test, +15% purchase conversion
  * scan_shortcut    - clean 50/50 test, +4% scans; strong pre-period
                       correlation so CUPED cuts variance a lot
  * onboarding_tour  - assigned 53/47 against a 50/50 allocation: SRM
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

START = dt.date(2026, 8, 1)
N_DAYS = 120
N_USERS = 30_000

EXPERIMENTS = [
    dict(experiment_id="paywall_copy_v2", name="Paywall copy v2",
         hypothesis="Benefit-led paywall copy lifts purchase conversion",
         primary_metric="purchasers", start=70, end=113, alloc=0.50, actual=0.50,
         trigger="paywall_view", effect=("purchase", 1.15)),
    dict(experiment_id="scan_shortcut", name="Home-screen scan shortcut",
         hypothesis="A one-tap scan shortcut increases completed scans",
         primary_metric="scans_completed", start=75, end=110, alloc=0.50, actual=0.50,
         trigger="app_open", effect=("scan", 1.04)),
    dict(experiment_id="onboarding_tour", name="Onboarding tour",
         hypothesis="A guided tour increases early engagement",
         primary_metric="scans_completed", start=60, end=100, alloc=0.50, actual=0.53,
         trigger="app_open", effect=("scan", 1.00)),
]


def generate(seed: int = 7) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    users = np.array([f"u{i:06d}" for i in range(N_USERS)])
    lam = rng.gamma(2.0, 0.5, N_USERS)  # latent engagement, mean 1
    signup = rng.integers(0, 90, N_USERS)
    platform_home = rng.choice(["web", "desktop", "ios", "android"], N_USERS, p=[0.25, 0.35, 0.2, 0.2])
    country = rng.choice(["US", "GB", "DE", "IN", "BR", "JP"], N_USERS, p=[0.5, 0.1, 0.1, 0.1, 0.1, 0.1])

    # ---- active (user, day) pairs with a retention curve
    days = np.arange(N_DAYS)
    age = days[None, :] - signup[:, None]
    p_active = np.where(age >= 0, np.minimum(0.6, 0.15 * lam[:, None]) * (0.35 + 0.65 * np.exp(-np.maximum(age, 0) / 14)), 0)
    p_active[np.arange(N_USERS), signup] = 1.0  # active on signup day
    ui, di = np.nonzero(rng.random((N_USERS, N_DAYS)) < p_active)
    n_act = len(ui)
    base_sec = rng.uniform(0, 20 * 3600, n_act)
    plat = np.where(rng.random(n_act) < 0.1, rng.choice(["web", "desktop", "ios", "android"], n_act), platform_home[ui])

    paywall = rng.random(n_act) < 0.15

    # ---- assignments (triggered at exposure) -- computed before outcomes so effects can apply
    assign_rows = []
    variant_of: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for e in EXPERIMENTS:
        mask = (di >= e["start"]) & (di <= e["end"])
        if e["trigger"] == "paywall_view":
            mask &= paywall
        idx = np.nonzero(mask)[0]
        order = np.lexsort((base_sec[idx], di[idx], ui[idx]))
        idx = idx[order]
        first = idx[np.r_[True, ui[idx][1:] != ui[idx][:-1]]] if len(idx) else idx
        treat = rng.random(len(first)) < e["actual"]
        a_day = np.full(N_USERS, 10_000)
        a_treat = np.zeros(N_USERS, dtype=bool)
        a_day[ui[first]] = di[first]
        a_treat[ui[first]] = treat
        variant_of[e["experiment_id"]] = (a_day, a_treat)
        ts = [pd.Timestamp(START) + pd.Timedelta(days=int(d), seconds=float(s)) for d, s in zip(di[first], base_sec[first])]
        assign_rows.append(pd.DataFrame({
            "experiment_id": e["experiment_id"], "user_id": users[ui[first]],
            "variant": np.where(treat, "treatment", "control"), "assigned_ts": ts,
        }))

    scan_mult = np.ones(n_act)
    buy_mult = np.ones(n_act)
    for e in EXPERIMENTS:
        a_day, a_treat = variant_of[e["experiment_id"]]
        on = a_treat[ui] & (di >= a_day[ui])
        kind, mult = e["effect"]
        if kind == "scan":
            scan_mult = np.where(on, scan_mult * mult, scan_mult)
        else:
            buy_mult = np.where(on, buy_mult * mult, buy_mult)

    n_scans = rng.poisson(0.9 * lam[ui] * scan_mult)
    purchase = paywall & (rng.random(n_act) < np.minimum(0.06 * lam[ui] * buy_mult, 0.5))
    trial = paywall & ~purchase & (rng.random(n_act) < 0.1)

    # ---- explode into events
    parts = []

    def add(mask_or_idx, name, offset_min_lo, offset_min_hi, revenue=None):
        idx = mask_or_idx if mask_or_idx.dtype != bool else np.nonzero(mask_or_idx)[0]
        off = rng.uniform(offset_min_lo, offset_min_hi, len(idx)) * 60
        parts.append(pd.DataFrame({
            "_d": di[idx], "_s": base_sec[idx] + off, "user_id": users[ui[idx]], "event_name": name,
            "platform": plat[idx], "country": country[ui[idx]],
            "revenue": revenue if revenue is not None else np.nan,
        }))

    all_idx = np.arange(n_act)
    add(all_idx, "app_open", 0, 0)
    scan_idx = np.repeat(all_idx, n_scans)
    add(scan_idx, "scan_started", 1, 40)
    done = scan_idx[rng.random(len(scan_idx)) < 0.88]
    add(done, "scan_completed", 41, 45)
    add(paywall, "paywall_view", 46, 60)
    add(trial, "trial_start", 61, 62)
    price = rng.choice([29.99, 49.99, 79.99], purchase.sum(), p=[0.5, 0.35, 0.15])
    add(purchase, "purchase", 61, 70, revenue=price)

    ev = pd.concat(parts, ignore_index=True)
    ev["event_ts"] = pd.Timestamp(START) + pd.to_timedelta(ev["_d"], unit="D") + pd.to_timedelta(ev["_s"], unit="s")
    ev["event_date"] = ev["event_ts"].dt.date
    mobile = ev["platform"].isin(["ios", "android"])
    ev["app_version"] = np.where(ev["_d"] < 50, "8.1", np.where(mobile & (ev["_d"] >= 90), "8.3", "8.2"))
    ev = ev[["event_ts", "event_date", "user_id", "event_name", "platform", "country", "app_version", "revenue"]]
    ev = ev.sort_values("event_ts", ignore_index=True)

    exps = pd.DataFrame([{
        "experiment_id": e["experiment_id"], "name": e["name"], "hypothesis": e["hypothesis"],
        "primary_metric": e["primary_metric"],
        "start_date": START + dt.timedelta(days=e["start"]), "end_date": START + dt.timedelta(days=e["end"]),
        "allocation": f"control:{1 - e['alloc']:.2f},treatment:{e['alloc']:.2f}",
        "status": "concluded",
    } for e in EXPERIMENTS])

    return {"events": ev, "experiment_assignments": pd.concat(assign_rows, ignore_index=True), "experiments": exps}


def load_into_duckdb(con, catalog: str, schema: str, seed: int = 7) -> None:
    for name, df in generate(seed).items():
        con.register(f"_tmp_{name}", df)
        con.execute(f"CREATE TABLE {catalog}.{schema}.{name} AS SELECT * FROM _tmp_{name}")
        con.unregister(f"_tmp_{name}")
