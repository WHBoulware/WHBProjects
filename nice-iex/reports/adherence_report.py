"""
Schedule adherence & conformance: NICE IEX schedules vs. Amazon Connect agent states.

This reproduces the logic of IEX real-time adherence (RTA) outside the tool, which is useful for auditing
RTA, building custom adherence reporting, or checking the ACD-to-WFM state feed:

  1. Parse the Connect Agent Event Stream into continuous state intervals per agent (LOGOUT => Offline)
  2. Expand IEX schedule segments to a 1-minute grid
  3. Map each scheduled activity to its expected Connect status (config/activity_state_map.csv)
  4. Adherence   = minutes in the expected status / scheduled minutes
     Conformance = minutes actually worked / minutes scheduled to work
  5. Exceptions  = runs of >= 5 consecutive out-of-adherence minutes (what RTA would flag for follow-up)

Outputs: nice-iex/output/adherence_by_agent.csv, adherence_exceptions.csv, images/iex_adherence_*.png
Run from repo root:  python nice-iex/reports/adherence_report.py
"""
from pathlib import Path
import gzip, json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "nice-iex" / "output"; OUT.mkdir(exist_ok=True)
IMG = ROOT / "images"
TZ = "America/New_York"
DAY = "2026-06-22"
EXC_MIN = 5

amap = pd.read_csv(ROOT / "nice-iex/config/activity_state_map.csv")
expected = dict(zip(amap.iex_activity, amap.connect_agent_status))
worked_act = set(amap[amap.counts_as_worked].iex_activity)
worked_status = set(amap[amap.counts_as_worked].connect_agent_status)
roster = pd.read_csv(ROOT / "nice-iex/data/iex_agent_roster.csv")

# ---- 1. Agent events -> state intervals ----
with gzip.open(ROOT / f"amazon-connect/data/agent_events/agent-events-{DAY}.jsonl.gz", "rt") as f:
    ev = pd.DataFrame([{"username": e["CurrentAgentSnapshot"]["Configuration"]["Username"],
                        "ts": pd.Timestamp(e["EventTimestamp"]).tz_convert(TZ),
                        "type": e["EventType"],
                        "status": "Offline" if e["EventType"] == "LOGOUT" else e["CurrentAgentSnapshot"]["AgentStatus"]["Name"]}
                       for e in map(json.loads, f) if e["EventType"] in ("LOGIN", "LOGOUT", "STATE_CHANGE")])
ev = ev.sort_values(["username", "ts"])
day_start = pd.Timestamp(f"{DAY} 00:00").tz_localize(TZ)
grid = pd.date_range(day_start, periods=24 * 60, freq="1min")

def minute_states(g):
    """Status at the start of every minute of the day ('Offline' before the first event)."""
    s = pd.Series(g.status.values, index=g.ts.dt.floor("1min"))
    s = s[~s.index.duplicated(keep="last")]
    return s.reindex(grid, method="ffill").fillna("Offline")

actual = {u: minute_states(g) for u, g in ev.groupby("username")}

# ---- 2-3. Schedules -> 1-minute grid of expected status ----
sched = pd.read_csv(ROOT / f"nice-iex/data/iex_schedule_detail_{DAY}.csv")
logon = dict(zip(roster.iex_agent_id, roster.acd_logon.str.lower()))
rows, exc = [], []
for aid, g in sched.groupby("iex_agent_id"):
    user = logon.get(aid)
    act = pd.Series(index=grid, dtype=object)
    for r in g.itertuples():
        act[(grid >= pd.Timestamp(f"{DAY} {r.start}").tz_localize(TZ)) & (grid < pd.Timestamp(f"{DAY} {r.end}").tz_localize(TZ))] = r.activity
    act = act.dropna()
    real = actual.get(user, pd.Series("Offline", index=grid)).reindex(act.index)
    exp = act.map(expected)
    ok = real.values == exp.values
    worked_sched = act.isin(worked_act).sum()
    worked_real = (real.isin(worked_status) & act.isin(worked_act)).sum()
    rows.append({"iex_agent_id": aid, "agent_name": g.agent_name.iloc[0], "acd_logon": user,
                 "scheduled_min": len(act), "in_adherence_min": int(ok.sum()), "out_adherence_min": int((~ok).sum()),
                 "adherence_pct": round(ok.mean(), 4),
                 "scheduled_work_min": int(worked_sched), "actual_work_min": int(worked_real),
                 "conformance_pct": round(worked_real / worked_sched, 4) if worked_sched else None,
                 "late_login_min": int((real.values[:30] == "Offline").sum()),
                 "logon_issue": ("no Connect events" if user not in actual else
                                 "logon shared with another IEX agent" if list(logon.values()).count(user) > 1 else "")})
    # exceptions: consecutive out-of-adherence runs
    run_id = (pd.Series(ok, index=act.index) != pd.Series(ok, index=act.index).shift()).cumsum()
    for _, r in pd.DataFrame({"ok": ok, "sched": act.values, "actual": real.values, "run": run_id.values},
                             index=act.index).groupby("run"):
        if not r.ok.iloc[0] and len(r) >= EXC_MIN:
            exc.append({"iex_agent_id": aid, "agent_name": g.agent_name.iloc[0], "start": r.index[0].strftime("%H:%M"),
                        "end": (r.index[-1] + pd.Timedelta(minutes=1)).strftime("%H:%M"), "minutes": len(r),
                        "scheduled": r.sched.mode()[0], "actual": r.actual.mode()[0]})

adh = pd.DataFrame(rows).sort_values("adherence_pct")
adh.to_csv(OUT / "adherence_by_agent.csv", index=False)
ex = pd.DataFrame(exc).sort_values(["minutes"], ascending=False)
ex.to_csv(OUT / "adherence_exceptions.csv", index=False)

team_adh = adh.in_adherence_min.sum() / adh.scheduled_min.sum()
team_conf = adh.actual_work_min.sum() / adh.scheduled_work_min.sum()
print(f"Billing MU {DAY}: adherence {team_adh:.1%}, conformance {team_conf:.1%}, "
      f"{(adh.adherence_pct < .90).sum()} of {len(adh)} agents under 90%, {len(ex)} exceptions >= {EXC_MIN} min")
print(ex.groupby(["scheduled", "actual"]).minutes.agg(["count", "sum"]).sort_values("sum", ascending=False).head(6))

# ---- Charts ----
fig, ax = plt.subplots(figsize=(10, 4.2))
colors = np.where(adh.adherence_pct >= .90, "#2E7D32", "#C62828")
ax.bar(range(len(adh)), adh.adherence_pct, color=colors)
ax.axhline(.90, ls="--", c="gray"); ax.text(len(adh) - .5, .905, "90% goal", ha="right", color="gray")
ax.set(ylim=(.6, 1), title=f"Schedule adherence by agent, Billing MU, {DAY} (team {team_adh:.1%})",
       ylabel="Adherence", xlabel="Agents (sorted)")
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}")); ax.set_xticks([])
plt.tight_layout(); plt.savefig(IMG / "iex_adherence_by_agent.png", dpi=110); plt.close()

# Schedule vs actual timeline for the 6 lowest-adherence agents
COL = {"Open": "#4C72B0", "Available": "#4C72B0", "Break": "#DD8452", "Lunch": "#55A868",
       "Meeting": "#8172B3", "Training": "#937860", "Offline": "#D0D0D0"}
worst = adh.head(6)
fig, ax = plt.subplots(figsize=(11, 5))
for i, r in enumerate(worst.itertuples()):
    g = sched[sched.iex_agent_id == r.iex_agent_id]
    for s in g.itertuples():
        st = pd.Timestamp(f"{DAY} {s.start}"); en = pd.Timestamp(f"{DAY} {s.end}")
        ax.barh(i * 2 + .45, (en - st) / pd.Timedelta(days=1), left=mdates.date2num(st), height=.7, color=COL[s.activity])
    a = actual.get(r.acd_logon)
    if a is not None:
        win = a[(a.index >= pd.Timestamp(f"{DAY} 07:00").tz_localize(TZ)) & (a.index < pd.Timestamp(f"{DAY} 21:00").tz_localize(TZ))]
        blocks = (win != win.shift()).cumsum()
        for _, b in win.groupby(blocks):
            st = b.index[0].tz_localize(None); en = b.index[-1].tz_localize(None) + pd.Timedelta(minutes=1)
            ax.barh(i * 2 - .45, (en - st) / pd.Timedelta(days=1), left=mdates.date2num(st), height=.7, color=COL[b.iloc[0]])
ax.set_yticks([i * 2 + d for i in range(len(worst)) for d in (.45, -.45)])
ax.set_yticklabels([f"{n}  {lab}" for n in worst.agent_name for lab in ("schedule", "actual")], fontsize=8)
ax.invert_yaxis(); ax.xaxis_date(); ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
ax.set_title("IEX schedule vs. Connect actual state: lowest-adherence agents")
handles = [plt.Rectangle((0, 0), 1, 1, color=COL[k]) for k in ["Open", "Break", "Lunch", "Meeting", "Training", "Offline"]]
ax.legend(handles, ["Open / Available", "Break", "Lunch", "Meeting", "Training", "Offline"], ncol=6, fontsize=8,
          loc="upper center", bbox_to_anchor=(.5, -.08), frameon=False)
plt.tight_layout(); plt.savefig(IMG / "iex_schedule_vs_actual.png", dpi=110); plt.close()
