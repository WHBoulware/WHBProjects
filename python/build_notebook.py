"""Builds python/contact_center_forecasting.ipynb (run, then execute with nbconvert)."""
import nbformat as nbf

nb = nbf.v4.new_notebook()
md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
nb.cells = [
md("""# Contact Center Volume Forecasting & Staffing (Python)

**Business question:** How many calls will each queue receive over the next 8 weeks, and how many agents do we need per interval to hit an 80/30 service level?

**Tools:** pandas · NumPy · matplotlib · seaborn · statsmodels (Holt-Winters)

**Data:** synthetic 30-minute interval data, Jan 2025 – Jun 2026 (see `data/generate_data.py`)."""),
code("""import pandas as pd, numpy as np, math
import matplotlib.pyplot as plt, seaborn as sns
from statsmodels.tsa.holtwinters import ExponentialSmoothing
sns.set_theme(style="whitegrid", palette="deep")
plt.rcParams["figure.dpi"] = 110
IMG = "../images/"

iv = pd.read_csv("../data/raw/interval_volume.csv", parse_dates=["date"])
print(iv.shape); iv.head()"""),
md("## 1. Data quality checks"),
code("""checks = {
    "missing values": int(iv.isna().sum().sum()),
    "duplicate rows (date/interval/queue)": int(iv.duplicated(["date","interval_start","queue"]).sum()),
    "handled + abandoned != offered": int((iv.handled + iv.abandoned != iv.offered).sum()),
    "in-SLA > handled": int((iv.answered_in_sla > iv.handled).sum()),
}
pd.Series(checks, name="count")"""),
md("## 2. Exploratory analysis"),
code("""daily = (iv.groupby(["date","queue"]).agg(offered=("offered","sum"), handled=("handled","sum"),
         abandoned=("abandoned","sum"), in_sla=("answered_in_sla","sum")).reset_index())
daily["service_level"] = daily.in_sla / daily.handled
weekly = daily.set_index("date").groupby("queue")["offered"].resample("W-SUN").sum().reset_index()
weekly = weekly[(weekly.date >= daily.date.min() + pd.Timedelta(days=6)) & (weekly.date <= daily.date.max())]  # full weeks only

fig, ax = plt.subplots(figsize=(11,4))
sns.lineplot(data=weekly, x="date", y="offered", hue="queue", ax=ax, linewidth=2)
ax.set(title="Weekly calls offered by queue", xlabel="", ylabel="Calls offered")
plt.tight_layout(); plt.savefig(IMG+"py_weekly_volume.png"); plt.show()"""),
code("""iv["dow"] = iv.date.dt.day_name().str[:3]
heat = iv.pivot_table(index="interval_start", columns="dow", values="offered", aggfunc="mean")
heat = heat[["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]]
fig, ax = plt.subplots(figsize=(8,7))
sns.heatmap(heat, cmap="Blues", ax=ax, cbar_kws={"label":"Avg calls / interval / queue"})
ax.set(title="Arrival pattern: interval x day of week", xlabel="", ylabel="Interval start")
plt.tight_layout(); plt.savefig(IMG+"py_arrival_heatmap.png"); plt.show()"""),
code("""# Service level vs. occupancy-style pressure: calls per staffed agent
iv["calls_per_agent"] = iv.offered / iv.staffed_agents
iv["sl"] = iv.answered_in_sla / iv.handled.replace(0, np.nan)
samp = iv.dropna().sample(4000, random_state=1)
fig, ax = plt.subplots(figsize=(8,4.5))
sns.scatterplot(data=samp, x="calls_per_agent", y="sl", hue="queue", alpha=.35, s=12, ax=ax)
ax.axhline(.8, ls="--", c="gray"); ax.text(ax.get_xlim()[1]*.98, .81, "80% target", ha="right", color="gray")
ax.set(title="Understaffed intervals miss service level", xlabel="Calls offered per staffed agent", ylabel="Service level")
plt.tight_layout(); plt.savefig(IMG+"py_sl_vs_load.png"); plt.show()"""),
md("""## 3. Forecast daily volume

Two models, backtested on the last 8 weeks:
1. **Holt-Winters** (additive trend, multiplicative weekly seasonality) as a baseline.
2. **Feature regression** (OLS on log volume): day of week, month, first-5-days-of-month flag (billing statements), holiday flag, and trend.

The model with the lower holdout WAPE per queue is refit on all data and used for the forward forecast."""),
code("""import statsmodels.formula.api as smf
H = 56  # 8 weeks
HOLIDAYS = pd.to_datetime(["2025-01-01","2025-05-26","2025-07-04","2025-09-01","2025-11-27","2025-12-25",
                           "2026-01-01","2026-05-25","2026-07-03","2026-09-07"])
def features(idx):
    f = pd.DataFrame(index=idx)
    f["dow"] = idx.dayofweek.astype(str); f["month"] = idx.month.astype(str)
    f["early_month"] = (idx.day <= 5).astype(int); f["holiday"] = idx.isin(HOLIDAYS).astype(int)
    f["t"] = (idx - pd.Timestamp("2025-01-01")).days / 365.25
    return f
FORMULA = "np.log(y) ~ C(dow) + C(month) + early_month + holiday + t"

def wape(p, a): return abs(p - a).sum() / a.sum()
results, forecasts = [], {}
for q, g in daily.groupby("queue"):
    s = g.set_index("date")["offered"].asfreq("D")
    train, test = s[:-H], s[-H:]
    hw = ExponentialSmoothing(train, trend="add", seasonal="mul", seasonal_periods=7).fit().forecast(H)
    reg_m = smf.ols(FORMULA, data=features(train.index).assign(y=train.values)).fit()
    reg = np.exp(reg_m.predict(features(test.index)))
    best = "Regression" if wape(reg, test) < wape(hw, test) else "Holt-Winters"
    results.append({"queue": q, "Holt-Winters WAPE": wape(hw, test), "Regression WAPE": wape(reg, test), "selected": best})
    fut_idx = pd.date_range(s.index.max() + pd.Timedelta(days=1), periods=H)
    if best == "Regression":
        m = smf.ols(FORMULA, data=features(s.index).assign(y=s.values)).fit()
        fut = pd.Series(np.exp(m.predict(features(fut_idx))).values, index=fut_idx)
        back = reg
    else:
        fut = ExponentialSmoothing(s, trend="add", seasonal="mul", seasonal_periods=7).fit().forecast(H)
        back = hw
    forecasts[q] = (s, test, back, fut)
acc = pd.DataFrame(results).set_index("queue")
print(acc.to_string(formatters={c: "{:.1%}".format for c in ["Holt-Winters WAPE","Regression WAPE"]}))"""),
code("""fig, axes = plt.subplots(3, 1, figsize=(11, 9), sharex=True)
for ax, (q, (s, test, back, fut)) in zip(axes, forecasts.items()):
    best = acc.loc[q, "selected"]
    s[-150:].plot(ax=ax, color="#4C72B0", label="Actual")
    back.plot(ax=ax, color="#DD8452", ls="--", label=f"Backtest ({best})")
    fut.plot(ax=ax, color="#55A868", label="Forward forecast")
    ax.set(title=f"{q}: {best}, holdout WAPE {acc.loc[q, best + ' WAPE']:.1%}", ylabel="Calls/day", xlabel="")
    ax.legend(loc="upper left", fontsize=8)
plt.tight_layout(); plt.savefig(IMG+"py_forecast.png"); plt.show()"""),
md("""## 4. Convert forecast to staffing (Erlang C)

Erlang C gives the probability a caller waits, given traffic intensity *A* (Erlangs) and *N* agents. We find the minimum *N* meeting 80% of calls answered within 30 seconds, then apply 30% shrinkage (breaks, training, PTO)."""),
code("""def erlang_c(A, N):
    if N <= A: return 1.0
    top = (A**N / math.factorial(N)) * (N / (N - A))
    bottom = sum(A**k / math.factorial(k) for k in range(N)) + top
    return top / bottom

def agents_required(calls, aht, interval_sec=1800, target_sl=.80, asa_t=30, max_occ=.90):
    A = calls * aht / interval_sec
    N = max(1, math.ceil(A))
    while True:
        sl = 1 - erlang_c(A, N) * math.exp(-(N - A) * asa_t / aht)
        if sl >= target_sl and A / N <= max_occ: return N, sl
        N += 1

# Forward forecast for the first future Monday, spread to intervals with the historical intraday profile
SHRINK = .30
profile = (iv[iv.dow=="Mon"].groupby(["queue","interval_start"]).offered.mean()
           / iv[iv.dow=="Mon"].groupby("queue").offered.mean().mul(24))
aht_recent = iv[iv.date >= iv.date.max() - pd.Timedelta(days=28)].groupby("queue").aht_sec.mean()
rows = []
for q, (_, _, _, fut) in forecasts.items():
    day = fut[fut.index.dayofweek == 0].iloc[0]
    for itv, share in (profile[q] / profile[q].sum()).items():
        calls = day * share
        n, sl = agents_required(calls, aht_recent[q])
        rows.append({"queue": q, "interval": itv, "calls": calls, "agents_on_phone": n,
                     "scheduled_with_shrink": math.ceil(n / (1 - SHRINK)), "exp_sl": sl})
staff = pd.DataFrame(rows)
staff.pivot(index="interval", columns="queue", values="scheduled_with_shrink").head(12)"""),
code("""pv = staff.pivot(index="interval", columns="queue", values="scheduled_with_shrink")
ax = pv.plot(kind="bar", stacked=True, figsize=(11,4), width=.85)
ax.set(title=f"Required scheduled agents by interval (forecast Monday, 80/30 SL, {SHRINK:.0%} shrinkage)",
       xlabel="Interval start", ylabel="Agents")
plt.tight_layout(); plt.savefig(IMG+"py_staffing.png"); plt.show()
print("Peak scheduled headcount:", int(pv.sum(axis=1).max()), "at", pv.sum(axis=1).idxmax())"""),
code("""best_w = {q: acc.loc[q, acc.loc[q,'selected'] + ' WAPE'] for q in acc.index}
mon_sun = daily.assign(d=daily.date.dt.dayofweek).groupby("d").offered.mean()
print("KEY FINDINGS")
print(f"- Mondays average {mon_sun[0]/mon_sun[6]:.1f}x Sunday volume; morning peak 10:00-11:00, second peak after lunch.")
early = daily[daily.queue=="Billing"].assign(e=lambda d: d.date.dt.day<=5).groupby("e").offered.mean()
print(f"- Billing volume is {early[True]/early[False]-1:.0%} higher in the first 5 days of the month (statement cycle).")
for q, w in best_w.items(): print(f"- {q}: {acc.loc[q,'selected']} selected, 8-week holdout WAPE {w:.1%}")
print(f"- Peak requirement on a forecast Monday: {int(pv.sum(axis=1).max())} scheduled agents at {pv.sum(axis=1).idxmax()} (80/30 SL, {SHRINK:.0%} shrinkage).")"""),
]
nbf.write(nb, "contact_center_forecasting.ipynb")
