"""
Generate synthetic Amazon Connect Contact Trace Records (CTRs) for one week (Mon 2026-06-22 .. Sun 2026-06-28).

Every queued contact in data/raw/interval_volume.csv for that week becomes one CTR, so CTR-based
reporting reconciles exactly to the rest of the portfolio. A small number of IVR-only (self-service)
contacts with no Queue are added, as in a real instance, to show why reporting must filter them out.

Format follows the Amazon Connect CTR data model (AWSContactTraceRecordFormatVersion 2017-03-10) as
delivered by Kinesis Data Firehose to S3: newline-delimited JSON, gzip, one file per day.
Timestamps are UTC ("Z"); the center operates on America/New_York time.

All IDs, ARNs, phone numbers and names are fictional.
Run from repo root:  python amazon-connect/generate_ctr.py
"""
from pathlib import Path
import gzip, json, uuid
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "amazon-connect" / "data" / "ctr"
OUT.mkdir(parents=True, exist_ok=True)

ACCOUNT = "123456789012"
INSTANCE_ID = "a1b2c3d4-0000-4000-8000-00000000c0de"
INSTANCE_ARN = f"arn:aws:connect:us-east-1:{ACCOUNT}:instance/{INSTANCE_ID}"
QUEUES = {"Billing": "q-billing-0001", "Tech Support": "q-techsupport-0002", "Sales": "q-sales-0003"}
DNIS = {"Billing": "+18135550100", "Tech Support": "+18135550200", "Sales": "+18135550300"}
WEEK = pd.date_range("2026-06-22", "2026-06-28")
TZ = "America/New_York"

iv = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])
iv = iv[iv.date.isin(WEEK)].reset_index(drop=True)
agents = pd.read_csv(ROOT / "data/raw/agents.csv")
agents["username"] = (agents.agent_name.str.split().str[0].str[0] + agents.agent_name.str.split().str[1]).str.lower() \
                     + agents.agent_id.astype(str)
team_users = agents.groupby("team").username.apply(list).to_dict()

def iso(ts):
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")

def ctr(q, enq, handled, in_sla, aht):
    init = enq - pd.Timedelta(seconds=int(rng.uniform(20, 75)))          # IVR / menu time before queue
    cid = str(uuid.UUID(int=int(rng.integers(0, 2**63)) << 64 | int(rng.integers(0, 2**63)), version=4))
    rec = {
        "AWSAccountId": ACCOUNT,
        "AWSContactTraceRecordFormatVersion": "2017-03-10",
        "Agent": None, "AgentConnectionAttempts": 0,
        "Attributes": {"IntentSelected": q.replace(" ", ""), "CustomerTier": str(rng.choice(["Standard", "Gold"], p=[.8, .2]))},
        "Channel": "VOICE", "ContactId": cid, "InitialContactId": None, "PreviousContactId": None, "NextContactId": None,
        "CustomerEndpoint": {"Address": f"+1813555{rng.integers(1000, 9999)}", "Type": "TELEPHONE_NUMBER"},
        "SystemEndpoint": {"Address": DNIS[q], "Type": "TELEPHONE_NUMBER"},
        "InitiationMethod": "INBOUND", "InitiationTimestamp": iso(init), "ConnectedToSystemTimestamp": iso(init),
        "InstanceARN": INSTANCE_ARN, "Queue": None, "Recording": None,
    }
    if handled:
        wait = rng.uniform(1, 29) if in_sla else rng.uniform(31, 300)
        deq = enq + pd.Timedelta(seconds=wait)
        hold = float(rng.choice([0, rng.uniform(20, 120)], p=[.75, .25]))
        acw = max(5.0, rng.normal(aht * .15, aht * .04))
        talk = max(30.0, aht - hold - acw) * rng.lognormal(0, .35) / np.exp(.35**2 / 2)
        acw_start = deq + pd.Timedelta(seconds=talk + hold)
        acw_end = acw_start + pd.Timedelta(seconds=acw)
        user = str(rng.choice(team_users[q]))
        rec["Agent"] = {
            "ARN": f"{INSTANCE_ARN}/agent/{uuid.uuid5(uuid.NAMESPACE_DNS, user)}", "Username": user,
            "ConnectedToAgentTimestamp": iso(deq), "AgentInteractionDuration": int(round(talk)),
            "CustomerHoldDuration": int(round(hold)), "NumberOfHolds": int(hold > 0), "LongestHoldDuration": int(round(hold)),
            "AfterContactWorkStartTimestamp": iso(acw_start), "AfterContactWorkEndTimestamp": iso(acw_end),
            "AfterContactWorkDuration": int(round(acw)),
            "RoutingProfile": {"ARN": f"{INSTANCE_ARN}/routing-profile/rp-{QUEUES[q]}", "Name": f"{q} Inbound"},
            "HierarchyGroups": {"Level1": {"GroupName": "Tampa Contact Center"}, "Level2": {"GroupName": q}},
        }
        rec["AgentConnectionAttempts"] = 1
        disc = acw_start
        rec["DisconnectReason"] = str(rng.choice(["CUSTOMER_DISCONNECT", "AGENT_DISCONNECT"], p=[.6, .4]))
    else:
        wait = rng.exponential(70) + 3
        deq = enq + pd.Timedelta(seconds=wait)
        disc = deq
        rec["DisconnectReason"] = "CUSTOMER_DISCONNECT"
    rec["Queue"] = {"ARN": f"{INSTANCE_ARN}/queue/{QUEUES[q]}", "Name": q, "EnqueueTimestamp": iso(enq),
                    "DequeueTimestamp": iso(deq), "Duration": int(round(wait))}
    rec["DisconnectTimestamp"] = iso(disc)
    rec["LastUpdateTimestamp"] = iso(disc + pd.Timedelta(seconds=int(rng.integers(2, 40))))
    return rec

def ivr_only(day):
    t = (pd.Timestamp(day).tz_localize(TZ) + pd.Timedelta(hours=8)
         + pd.Timedelta(seconds=float(rng.uniform(0, 12 * 3600))))
    return {"AWSAccountId": ACCOUNT, "AWSContactTraceRecordFormatVersion": "2017-03-10", "Agent": None,
            "AgentConnectionAttempts": 0, "Attributes": {"IntentSelected": "BalanceInquiry", "SelfServiceComplete": "true"},
            "Channel": "VOICE", "ContactId": str(uuid.uuid4()), "InitiationMethod": "INBOUND",
            "CustomerEndpoint": {"Address": f"+1813555{rng.integers(1000, 9999)}", "Type": "TELEPHONE_NUMBER"},
            "SystemEndpoint": {"Address": DNIS["Billing"], "Type": "TELEPHONE_NUMBER"},
            "InitiationTimestamp": iso(t), "ConnectedToSystemTimestamp": iso(t),
            "DisconnectTimestamp": iso(t + pd.Timedelta(seconds=float(rng.uniform(40, 150)))),
            "DisconnectReason": "CONTACT_FLOW_DISCONNECT", "InstanceARN": INSTANCE_ARN, "Queue": None, "Recording": None,
            "LastUpdateTimestamp": iso(t + pd.Timedelta(seconds=180))}

total = 0
for day, g in iv.groupby("date"):
    recs = []
    for r in g.itertuples(index=False):
        start = pd.Timestamp(f"{day.date()} {r.interval_start}").tz_localize(TZ)
        flags = [(True, True)] * r.answered_in_sla + [(True, False)] * (r.handled - r.answered_in_sla) + [(False, False)] * r.abandoned
        for handled, sla in flags:
            enq = start + pd.Timedelta(seconds=float(rng.uniform(0, 1799)))
            recs.append(ctr(r.queue, enq, handled, sla, r.aht_sec))
    recs += [ivr_only(day) for _ in range(int(len(recs) * .05))]
    recs.sort(key=lambda x: x["InitiationTimestamp"])
    with gzip.open(OUT / f"ctr-{day.date()}.jsonl.gz", "wt") as f:
        for x in recs:
            f.write(json.dumps(x, separators=(",", ":")) + "\n")
    total += len(recs)
    print(day.date(), f"{len(recs):,} CTRs")
print(f"total {total:,} CTRs -> {OUT}")

# ---- Connect user export (equivalent of ListUsers + DescribeUser), used by the IEX roster audit ----
users = agents.assign(
    Username=agents.username,
    FirstName=agents.agent_name.str.split().str[0], LastName=agents.agent_name.str.split().str[1],
    RoutingProfile=agents.team + " Inbound", HierarchyLevel2=agents.team,
    SecurityProfile="Agent", PhoneType="SOFT_PHONE", AutoAccept=False,
)[["Username", "FirstName", "LastName", "RoutingProfile", "HierarchyLevel2", "SecurityProfile", "PhoneType", "AutoAccept"]]
users.to_csv(ROOT / "amazon-connect" / "data" / "connect_users.csv", index=False)
print(f"connect users: {len(users)}")
