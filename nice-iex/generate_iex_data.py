"""
Generate synthetic NICE IEX WFM (TotalView-style) exports plus the Amazon Connect agent event stream
they are compared against. Week of Mon 2026-06-22.

Outputs
  nice-iex/data/iex_forecast_staffing_export.csv   30-min forecast + required + scheduled open staff, per CT
  nice-iex/data/iex_schedule_detail_2026-06-22.csv  schedule segments for the Billing MU on Monday
  nice-iex/data/iex_agent_roster.csv                IEX agent ID <-> ACD logon (Connect username) map
  amazon-connect/data/agent_events/agent-events-2026-06-22.jsonl.gz
                                                    Connect Agent Event Stream (STATE_CHANGE / LOGIN / LOGOUT)

Forecast method (what a WFM analyst would set up in IEX): weighted average of the same weekday and
interval over the prior 4 weeks (40/30/20/10), for both volume and AHT. Required staff = Erlang C at 80/30.

IMPORTANT: Column layouts are modeled on fields commonly found in IEX forecast, staffing and schedule
reports. They are NOT an official NICE file specification; real layouts depend on how the reports are
configured. All agents, IDs and values are fictional.
Run from repo root:  python nice-iex/generate_iex_data.py
"""
from pathlib import Path
import gzip, json, math, uuid
import numpy as np
import pandas as pd

rng = np.random.default_rng(11)
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "nice-iex" / "data"; DATA.mkdir(parents=True, exist_ok=True)
EVT = ROOT / "amazon-connect" / "data" / "agent_events"; EVT.mkdir(parents=True, exist_ok=True)
TZ = "America/New_York"
WEEK = pd.date_range("2026-06-22", "2026-06-28")
CT = {"Billing": (101, "MU 10 - Billing"), "Tech Support": (102, "MU 20 - Tech Support"), "Sales": (103, "MU 30 - Sales")}

# ---------------- 1. Forecast / staffing export ----------------
def erlang_c(A, N):
    if N <= A: return 1.0
    top = (A ** N / math.factorial(N)) * (N / (N - A))
    return top / (sum(A ** k / math.factorial(k) for k in range(N)) + top)

def required(calls, aht, sl=.8, t=30):
    if calls <= 0: return 0
    A = calls * aht / 1800
    N = max(1, math.ceil(A))
    while 1 - erlang_c(A, N) * math.exp(-(N - A) * t / aht) < sl or A / N > .9:
        N += 1
    return N

iv = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])
rows = []
W = [.4, .3, .2, .1]
for day in WEEK:
    hist = [iv[iv.date == day - pd.Timedelta(weeks=k)] for k in (1, 2, 3, 4)]
    for q, (ct_id, mu) in CT.items():
        base = [h[h.queue == q].set_index("interval_start") for h in hist]
        for itv in base[0].index:
            calls = sum(w * b.loc[itv, "offered"] for w, b in zip(W, base))
            aht = sum(w * b.loc[itv, "aht_sec"] * b.loc[itv, "handled"] for w, b in zip(W, base)) / \
                  max(sum(w * b.loc[itv, "handled"] for w, b in zip(W, base)), 1)
            req = required(calls, aht)
            # Schedules never fit the requirement exactly: over in shoulders, short at the peaks
            peak = itv in ("10:00", "10:30", "11:00", "13:30", "14:00")
            sched = max(0, round(req * rng.normal(.93 if peak else 1.06, .05)))
            rows.append({"date": day.date(), "period": itv, "ct_id": ct_id, "ct_name": q, "mu": mu,
                         "fcst_contacts": round(calls, 1), "fcst_aht": round(aht, 0),
                         "req_open": req, "sched_open": sched, "net_staff": sched - req})
fc = pd.DataFrame(rows)
fc.to_csv(DATA / "iex_forecast_staffing_export.csv", index=False)
print(f"forecast export: {len(fc):,} rows")

# ---------------- 2. Roster / ID map ----------------
agents = pd.read_csv(ROOT / "data/raw/agents.csv")
agents["connect_username"] = (agents.agent_name.str.split().str[0].str[0] + agents.agent_name.str.split().str[1]).str.lower() \
                             + agents.agent_id.astype(str)
roster = pd.DataFrame({
    "iex_agent_id": agents.agent_id + 40000,
    "agent_name": agents.agent_name,
    "mu": agents.team.map(lambda t: CT[t][1]),
    "acd_logon": agents.connect_username,
    "seniority_date": agents.hire_date,
    "status": "Active",
})
# Deliberate data-quality issues for the roster audit to catch
roster.loc[3, "acd_logon"] = roster.loc[3, "acd_logon"].upper()                 # case mismatch
roster.loc[8, "acd_logon"] = roster.loc[9, "acd_logon"]                          # duplicate logon
roster.loc[60, "acd_logon"] = None                                               # blank logon
roster.loc[75, "mu"] = "MU 10 - Billing"                                         # wrong MU vs Connect routing
roster = roster.drop(index=110)                                                  # agent missing from IEX
roster = pd.concat([roster, pd.DataFrame([{"iex_agent_id": 49999, "agent_name": "Former Agent", "mu": "MU 30 - Sales",
                    "acd_logon": "fagent0999", "seniority_date": "2020-03-02", "status": "Active"}])])  # termed in Connect
roster.to_csv(DATA / "iex_agent_roster.csv", index=False)

# ---------------- 3. Schedules (Billing MU, Monday) ----------------
day = pd.Timestamp("2026-06-22")
bill = agents[agents.team == "Billing"].reset_index(drop=True)
starts = rng.choice(pd.date_range(day + pd.Timedelta(hours=7, minutes=45), day + pd.Timedelta(hours=11, minutes=30), freq="15min"),
                    size=len(bill))
seg = []
for a, st in zip(bill.itertuples(), sorted(starts)):
    st = pd.Timestamp(st); end = st + pd.Timedelta(hours=8, minutes=30)
    b1 = st + pd.Timedelta(hours=2, minutes=int(rng.choice([0, 15])))
    lu = st + pd.Timedelta(hours=4, minutes=int(rng.choice([0, 15, 30])))
    b2 = lu + pd.Timedelta(hours=2, minutes=int(rng.choice([0, 15])))
    blocks = [(b1, 15, "Break"), (lu, 30, "Lunch"), (b2, 15, "Break")]
    if rng.random() < .2:
        m = lu + pd.Timedelta(minutes=60)
        blocks.append((m, 30, str(rng.choice(["Meeting", "Training"]))))
    blocks.sort()
    t = st
    for bs, mins, act in blocks:
        if bs > t: seg.append((a.agent_id + 40000, a.agent_name, "Open", t, bs))
        seg.append((a.agent_id + 40000, a.agent_name, act, bs, bs + pd.Timedelta(minutes=mins)))
        t = bs + pd.Timedelta(minutes=mins)
    seg.append((a.agent_id + 40000, a.agent_name, "Open", t, end))
sched = pd.DataFrame(seg, columns=["iex_agent_id", "agent_name", "activity", "start", "end"])
sched.insert(1, "date", day.date())
sched["start"] = sched.start.dt.strftime("%H:%M"); sched["end"] = sched.end.dt.strftime("%H:%M")
sched.to_csv(DATA / f"iex_schedule_detail_{day.date()}.csv", index=False)
print(f"schedule segments: {len(sched)} for {sched.iex_agent_id.nunique()} agents")

# ---------------- 4. Connect agent event stream (actual states) ----------------
STATUS = {"Open": "Available", "Break": "Break", "Lunch": "Lunch", "Meeting": "Meeting", "Training": "Training"}
ACCOUNT, INSTANCE_ARN = "123456789012", "arn:aws:connect:us-east-1:123456789012:instance/a1b2c3d4-0000-4000-8000-00000000c0de"
user = dict(zip(agents.agent_id + 40000, agents.connect_username))
habit = {aid: rng.normal(0, 1) for aid in sched.iex_agent_id.unique()}   # some agents are consistently looser

events = []
def snap(u, status, ts):
    return {"AgentStatus": {"ARN": f"{INSTANCE_ARN}/agent-state/{status.lower()}", "Name": status,
                            "StartTimestamp": ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.000Z")},
            "Configuration": {"Username": u, "FirstName": u[0].upper(), "LastName": u[1:-4].title(),
                              "RoutingProfile": {"Name": "Billing Inbound"},
                              "AgentHierarchyGroups": {"Level1": {"Name": "Tampa Contact Center"}, "Level2": {"Name": "Billing"}}},
            "Contacts": []}
def emit(aid, etype, ts, status, prev):
    u = user[aid]
    events.append({"AWSAccountId": ACCOUNT, "AgentARN": f"{INSTANCE_ARN}/agent/{uuid.uuid5(uuid.NAMESPACE_DNS, u)}",
                   "CurrentAgentSnapshot": snap(u, status, ts), "PreviousAgentSnapshot": snap(u, prev, ts) if prev else None,
                   "EventId": str(uuid.UUID(int=int(rng.integers(0, 2**62)))), "EventTimestamp":
                   ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.000Z"), "EventType": etype,
                   "InstanceARN": INSTANCE_ARN, "Version": "2019-05-25"})

for aid, g in sched.groupby("iex_agent_id"):
    h = habit[aid]
    segs = [(r.activity, pd.Timestamp(f"{day.date()} {r.start}").tz_localize(TZ),
             pd.Timestamp(f"{day.date()} {r.end}").tz_localize(TZ)) for r in g.itertuples()]
    # actual transition times = scheduled times + individual drift (seconds)
    def jitter(late_bias):
        return pd.Timedelta(seconds=float(max(-120, rng.normal(60 * late_bias * max(h, 0) + 20, 75))))
    login = segs[0][1] + jitter(4)
    emit(aid, "LOGIN", login, "Offline", None)
    prev = "Offline"
    cur_t = login
    for i, (act, s, e) in enumerate(segs):
        t = login if i == 0 else s + (jitter(3) if segs[i - 1][0] != "Open" else jitter(.5))   # returns run late
        t = max(t, cur_t + pd.Timedelta(seconds=30))
        status = STATUS[act]
        emit(aid, "STATE_CHANGE", t, status, prev); prev, cur_t = status, t
        # occasional unscheduled aux during Open time
        if act == "Open" and rng.random() < .12 + .05 * max(h, 0) and (e - s) > pd.Timedelta(minutes=60):
            u0 = s + (e - s) * float(rng.uniform(.3, .7))
            emit(aid, "STATE_CHANGE", u0, "Break", prev)
            emit(aid, "STATE_CHANGE", u0 + pd.Timedelta(minutes=float(rng.uniform(4, 14))), "Available", "Break")
            prev = "Available"
    end = segs[-1][2] - pd.Timedelta(minutes=float(rng.choice([0, 0, 0, 0, 12, 25])))  # some leave early
    end += pd.Timedelta(seconds=float(rng.uniform(0, 90)))
    emit(aid, "STATE_CHANGE", end, "Offline", prev)
    emit(aid, "LOGOUT", end + pd.Timedelta(seconds=2), "Offline", "Offline")

events.sort(key=lambda e: e["EventTimestamp"])
with gzip.open(EVT / f"agent-events-{day.date()}.jsonl.gz", "wt") as f:
    for e in events:
        f.write(json.dumps(e, separators=(",", ":")) + "\n")
print(f"agent events: {len(events):,}")
