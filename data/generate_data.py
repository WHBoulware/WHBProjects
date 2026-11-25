"""
Generate a synthetic (fictional) contact center dataset used by every project in this portfolio.

Outputs (in data/raw/):
  interval_volume.csv  - 30-minute interval queue stats, Jan 2025 - Jun 2026
  agents.csv           - agent roster (dimension)
  agent_daily.csv      - daily agent performance (handled, AHT, adherence, CSAT, QA)

All names and numbers are randomly generated. Seeded for reproducibility.
Run:  python data/generate_data.py
"""
from pathlib import Path
import numpy as np
import pandas as pd

rng = np.random.default_rng(42)
OUT = Path(__file__).parent / "raw"
OUT.mkdir(parents=True, exist_ok=True)

START, END = "2025-01-01", "2026-06-30"
dates = pd.date_range(START, END, freq="D")
intervals = pd.date_range("08:00", "19:30", freq="30min").time  # 24 intervals, 8am-8pm

QUEUES = {
    #             base daily calls, base AHT sec, annual growth
    "Billing":      (1400, 420, 0.06),
    "Tech Support": (1000, 610, 0.10),
    "Sales":        (600,  380, 0.03),
}
DOW_FACTOR = np.array([1.18, 1.05, 1.00, 0.97, 0.95, 0.55, 0.40])  # Mon..Sun
# Intraday curve: morning peak ~10-11am, post-lunch peak ~2pm
x = np.arange(24)
INTRADAY = 0.6 * np.exp(-((x - 5) ** 2) / 10) + 0.45 * np.exp(-((x - 12) ** 2) / 12) + 0.15
INTRADAY = INTRADAY / INTRADAY.sum()
# Billing spikes in first week of month (statements); holidays reduce volume
HOLIDAYS = pd.to_datetime([
    "2025-01-01", "2025-05-26", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
    "2026-01-01", "2026-05-25",
])

rows = []
for d in dates:
    t = (d - pd.Timestamp(START)).days / 365.25
    month_season = 1 + 0.08 * np.cos(2 * np.pi * (d.month - 1) / 12)  # higher in winter
    for q, (base, aht_base, growth) in QUEUES.items():
        daily = base * DOW_FACTOR[d.dayofweek] * month_season * (1 + growth) ** t
        if q == "Billing" and d.day <= 5:
            daily *= 1.25
        if d in HOLIDAYS:
            daily *= 0.25
        daily *= rng.normal(1, 0.05)
        offered = rng.poisson(np.maximum(daily * INTRADAY, 0.1))
        # staffing plan is imperfect -> service level varies
        aht = rng.normal(aht_base, aht_base * 0.06, 24) * (1 - 0.03 * t)  # AHT improves slowly
        workload_erl = offered * aht / 1800
        staffed = np.maximum(1, np.round(workload_erl * rng.normal(1.15, 0.08, 24) + 1)).astype(int)
        occ = np.clip(workload_erl / staffed, 0, 1.2)
        abandon_rate = np.clip(0.02 + 0.25 * np.maximum(occ - 0.85, 0) + rng.normal(0, 0.01, 24), 0, 0.4)
        abandoned = rng.binomial(offered, abandon_rate)
        handled = offered - abandoned
        sl_rate = np.clip(0.95 - 1.6 * np.maximum(occ - 0.75, 0) + rng.normal(0, 0.03, 24), 0.2, 1)
        in_sla = rng.binomial(handled, sl_rate)
        for i, tm in enumerate(intervals):
            rows.append((d.date(), tm.strftime("%H:%M"), q, offered[i], handled[i], abandoned[i],
                         round(float(aht[i]), 1), in_sla[i], staffed[i]))

iv = pd.DataFrame(rows, columns=["date", "interval_start", "queue", "offered", "handled", "abandoned",
                                 "aht_sec", "answered_in_sla", "staffed_agents"])
iv.to_csv(OUT / "interval_volume.csv", index=False)

# ---- Agents ----
first = ["Ava", "Liam", "Maya", "Noah", "Zoe", "Eli", "Nina", "Owen", "Ivy", "Jude", "Lena", "Cole", "Rosa",
         "Theo", "Gia", "Ezra", "Lucy", "Omar", "Tess", "Kai", "Mira", "Reed", "June", "Dev", "Sage", "Nico",
         "Ada", "Finn", "Leah", "Raj"]
last = ["Rivera", "Chen", "Patel", "Brooks", "Kim", "Nguyen", "Ortiz", "Hayes", "Shah", "Price", "Diaz",
        "Ford", "Lopez", "Grant", "Wells", "Moore", "Reyes", "Hart", "Cruz", "Bell"]
n_agents = 120
teams = {"Billing": 50, "Tech Support": 45, "Sales": 25}
agent_rows, aid = [], 1001
for team, n in teams.items():
    for _ in range(n):
        hire = pd.Timestamp("2019-01-01") + pd.Timedelta(days=int(rng.integers(0, 2600)))
        agent_rows.append((aid, f"{rng.choice(first)} {rng.choice(last)}", team,
                           rng.choice(["Tampa", "Remote"], p=[0.6, 0.4]),
                           f"SUP-{rng.integers(1, 9)}", hire.date()))
        aid += 1
agents = pd.DataFrame(agent_rows, columns=["agent_id", "agent_name", "team", "site", "supervisor", "hire_date"])
agents.to_csv(OUT / "agents.csv", index=False)

# ---- Agent daily performance (weekdays, last 6 months of data) ----
perf_dates = [d for d in pd.date_range("2026-01-01", END) if d.dayofweek < 5]
skill = rng.normal(0, 1, len(agents))  # latent agent skill
ad_rows = []
for i, a in agents.iterrows():
    aht_base = QUEUES[a.team][1]
    for d in perf_dates:
        if rng.random() < 0.08:  # PTO / absence
            continue
        tenure_yrs = (d - pd.Timestamp(a.hire_date)).days / 365.25
        tenure_eff = 1 - 0.12 * np.exp(-tenure_yrs)  # new hires are slower
        adherence = np.clip(rng.normal(0.91 + 0.02 * skill[i], 0.03), 0.6, 1.0)
        aht = aht_base / tenure_eff * (1 - 0.04 * skill[i]) * rng.normal(1, 0.07)
        handled = max(0, int(rng.normal(7.0 * 3600 * adherence * 0.82 / aht, 3)))
        csat = np.clip(rng.normal(4.2 + 0.15 * skill[i] + 1.5 * (adherence - 0.91), 0.25), 1, 5)
        qa = np.clip(rng.normal(86 + 4 * skill[i], 4), 50, 100)
        ad_rows.append((d.date(), a.agent_id, handled, round(aht, 1), round(adherence, 4),
                        round(csat, 2), round(qa, 1)))
ad = pd.DataFrame(ad_rows, columns=["date", "agent_id", "calls_handled", "aht_sec", "adherence_pct",
                                    "csat_avg", "qa_score"])
ad.to_csv(OUT / "agent_daily.csv", index=False)

print(f"interval_volume: {len(iv):,} rows | agents: {len(agents)} | agent_daily: {len(ad):,} rows")

# ---- Processed extracts for BI tools (Tableau / Power BI / Looker Studio) ----
PROC = Path(__file__).parent / "processed"
PROC.mkdir(exist_ok=True)
iv["handle_sec"] = (iv.aht_sec * iv.handled).round(0)
daily_kpi = (iv.groupby(["date", "queue"]).agg(offered=("offered", "sum"), handled=("handled", "sum"),
             abandoned=("abandoned", "sum"), answered_in_sla=("answered_in_sla", "sum"),
             handle_sec=("handle_sec", "sum"), agent_intervals=("staffed_agents", "sum")).reset_index())
daily_kpi.to_csv(PROC / "daily_queue_kpis.csv", index=False)
cal = pd.DataFrame({"date": dates})
cal["year"], cal["month_num"] = cal.date.dt.year, cal.date.dt.month
cal["month"], cal["week_start"] = cal.date.dt.strftime("%Y-%m"), (cal.date - pd.to_timedelta(cal.date.dt.dayofweek, "D"))
cal["day_name"], cal["is_weekend"] = cal.date.dt.day_name(), cal.date.dt.dayofweek >= 5
cal["is_holiday"] = cal.date.isin(HOLIDAYS)
cal.to_csv(PROC / "dim_date.csv", index=False)
print(f"processed: daily_queue_kpis {len(daily_kpi):,} rows, dim_date {len(cal)} rows")
