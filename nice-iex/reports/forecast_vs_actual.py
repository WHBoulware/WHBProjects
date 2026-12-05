"""
IEX forecast & staffing vs. Amazon Connect actuals: the weekly intraday performance review.

Joins the IEX forecast/staffing export to the interval report built from Connect CTRs, then answers:
  * How accurate was the forecast?  Interval WAPE and daily volume/AHT variance per contact type (CT)
  * Did we staff to the plan?       Scheduled vs. required (forecast) vs. actually staffed (Connect)
  * Volume problem or staffing problem? Required staff recalculated on ACTUAL volume/AHT (Erlang C)
    separates a missed forecast from a missed schedule when service level drops.

Outputs: nice-iex/output/forecast_accuracy_daily.csv, intraday_performance.csv, images/iex_intraday_*.png
Run from repo root:  python nice-iex/reports/forecast_vs_actual.py   (after amazon-connect/ctr_to_intervals.py)
"""
from pathlib import Path
import math
import pandas as pd
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "nice-iex" / "output"; OUT.mkdir(exist_ok=True)

def erlang_c(A, N):
    if N <= A: return 1.0
    top = (A ** N / math.factorial(N)) * (N / (N - A))
    return top / (sum(A ** k / math.factorial(k) for k in range(N)) + top)

def required(calls, aht, sl=.8, t=30):
    if not calls or calls <= 0 or not aht: return 0
    A = calls * aht / 1800
    N = max(1, math.ceil(A))
    while 1 - erlang_c(A, N) * math.exp(-(N - A) * t / aht) < sl or A / N > .9:
        N += 1
    return N

fc = pd.read_csv(ROOT / "nice-iex/data/iex_forecast_staffing_export.csv", parse_dates=["date"])
act = pd.read_csv(ROOT / "amazon-connect/output/interval_report.csv", parse_dates=["date"])
staffed = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])[["date", "interval_start", "queue", "staffed_agents"]]

df = (fc.merge(act, left_on=["date", "period", "ct_name"], right_on=["date", "interval_start", "queue"], how="left")
        .merge(staffed, on=["date", "interval_start", "queue"], how="left"))
df[["contacts_queued", "contacts_handled", "answered_within_30s"]] = df[["contacts_queued", "contacts_handled", "answered_within_30s"]].fillna(0)
df["req_on_actual"] = [required(c, a) for c, a in zip(df.contacts_queued, df.avg_handle_time)]
df["staff_vs_req_actual"] = df.staffed_agents - df.req_on_actual
df["volume_var_pct"] = (df.contacts_queued - df.fcst_contacts) / df.fcst_contacts
df["service_level"] = df.answered_within_30s / df.contacts_handled.where(df.contacts_handled > 0)
# Root cause per missed interval: did volume beat the forecast, or did staffing fall short of the plan?
miss = df.service_level < .80
df["miss_driver"] = ""
df.loc[miss & (df.req_on_actual > df.req_open) & (df.staffed_agents >= df.sched_open), "miss_driver"] = "Forecast (volume/AHT above plan)"
df.loc[miss & (df.staffed_agents < df.sched_open), "miss_driver"] = "Staffing (fewer agents than scheduled)"
df.loc[miss & (df.staffed_agents >= df.sched_open) & (df.req_on_actual <= df.req_open), "miss_driver"] = "Schedule (plan short of requirement)"
df.to_csv(OUT / "intraday_performance.csv", index=False)

g = df.groupby([df.date.dt.date.rename("date"), "ct_name"])
daily = pd.DataFrame({
    "fcst_contacts": g.fcst_contacts.sum().round(0),
    "actual_contacts": g.contacts_queued.sum(),
    "fcst_aht": g.apply(lambda x: (x.fcst_aht * x.fcst_contacts).sum() / x.fcst_contacts.sum()).round(0),
    "actual_aht": g.apply(lambda x: (x.avg_handle_time * x.contacts_handled).sum() / x.contacts_handled.sum()).round(0),
    "interval_wape": g.apply(lambda x: (x.contacts_queued - x.fcst_contacts).abs().sum() / x.contacts_queued.sum()),
    "service_level": g.answered_within_30s.sum() / g.contacts_handled.sum(),
    "intervals_missed_sl": g.apply(lambda x: int((x.service_level < .8).sum())),
}).reset_index()
daily["volume_var_pct"] = daily.actual_contacts / daily.fcst_contacts - 1
daily.to_csv(OUT / "forecast_accuracy_daily.csv", index=False)

wk = df.groupby("ct_name").apply(lambda x: pd.Series({
    "volume_var": x.contacts_queued.sum() / x.fcst_contacts.sum() - 1,
    "interval_wape": (x.contacts_queued - x.fcst_contacts).abs().sum() / x.contacts_queued.sum(),
    "aht_var": (x.avg_handle_time * x.contacts_handled).sum() / x.contacts_handled.sum()
               / ((x.fcst_aht * x.fcst_contacts).sum() / x.fcst_contacts.sum()) - 1}))
print("Week of 2026-06-22, forecast accuracy by CT:")
print(wk.to_string(formatters={c: "{:+.1%}".format for c in ["volume_var", "aht_var"]} | {"interval_wape": "{:.1%}".format}))
print("\nSL-missed intervals by driver:")
print(df[df.miss_driver != ""].groupby(["ct_name", "miss_driver"]).size().to_string())

# ---- Chart: Monday, Billing ----
m = df[(df.date == "2026-06-22") & (df.ct_name == "Billing")]
x = range(len(m))
fig, axes = plt.subplots(3, 1, figsize=(11, 8.5), sharex=True, gridspec_kw={"height_ratios": [1.1, 1.3, .8]})
axes[0].bar(x, m.contacts_queued, color="#4C72B0", alpha=.75, label="Actual (Connect)")
axes[0].plot(x, m.fcst_contacts, color="#DD8452", lw=2.5, marker="o", ms=3, label="Forecast (IEX)")
axes[0].set(ylabel="Contacts", title="Billing, Mon 2026-06-22: IEX plan vs. Amazon Connect actuals")
axes[0].legend(fontsize=8, loc="upper right")
axes[1].step(x, m.req_open, where="mid", color="#DD8452", lw=2, label="Required (forecast)")
axes[1].step(x, m.req_on_actual, where="mid", color="#C44E52", lw=2, ls="--", label="Required (actual volume)")
axes[1].step(x, m.sched_open, where="mid", color="#55A868", lw=2, label="Scheduled open (IEX)")
axes[1].step(x, m.staffed_agents, where="mid", color="#4C72B0", lw=2, label="Staffed (Connect)")
axes[1].set(ylabel="Agents"); axes[1].legend(fontsize=8, ncol=4, loc="upper right")
cols = ["#C62828" if v < .8 else "#2E7D32" for v in m.service_level.fillna(1)]
axes[2].bar(x, m.service_level, color=cols)
axes[2].axhline(.8, ls="--", c="gray")
axes[2].set(ylabel="Service level", ylim=(0, 1.05))
axes[2].yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
axes[2].set_xticks(list(x)); axes[2].set_xticklabels(m.period, rotation=90, fontsize=8)
plt.tight_layout(); plt.savefig(ROOT / "images/iex_intraday_billing.png", dpi=110); plt.close()
