"""
CTR -> interval reporting pipeline (DuckDB), plus reconciliation against the source interval data.

Steps
  1. Read the gzip JSONL CTRs exactly as Firehose lands them in S3 (nested structs, UTC timestamps)
  2. Flatten to one row per contact; drop IVR-only contacts (no Queue)
  3. Bucket by *enqueue* time in America/New_York 30-minute intervals (how Connect queue metrics are reported)
  4. Compute queue metrics using Amazon Connect definitions
  5. Reconcile offered / handled / abandoned / SL counts to data/raw/interval_volume.csv

Outputs: amazon-connect/output/interval_report.csv, agent_daily_report.csv, reconciliation.md
Run from repo root:  python amazon-connect/ctr_to_intervals.py
"""
from pathlib import Path
import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "amazon-connect" / "output"
OUT.mkdir(exist_ok=True)
con = duckdb.connect()
con.execute("SET TimeZone = 'America/New_York'")

# 1-2. Flatten. Struct fields are read with dot notation, as in Athena.
con.execute(f"""
CREATE OR REPLACE TABLE contacts AS
SELECT
    ContactId                                                     AS contact_id,
    Channel                                                       AS channel,
    Queue.Name                                                    AS queue,
    CAST(Queue.EnqueueTimestamp AS TIMESTAMPTZ)                   AS enqueue_ts,
    CAST(Queue.DequeueTimestamp AS TIMESTAMPTZ)                   AS dequeue_ts,
    Queue.Duration                                                AS queue_sec,
    Agent.Username                                                AS agent_username,
    CAST(Agent.ConnectedToAgentTimestamp AS TIMESTAMPTZ)          AS answered_ts,
    Agent.AgentInteractionDuration                                AS talk_sec,
    Agent.CustomerHoldDuration                                    AS hold_sec,
    Agent.AfterContactWorkDuration                                AS acw_sec,
    DisconnectReason                                              AS disconnect_reason,
    Attributes.CustomerTier                                       AS customer_tier
FROM read_json('{ROOT.as_posix()}/amazon-connect/data/ctr/*.jsonl.gz', format='newline_delimited',
               maximum_object_size=1048576, union_by_name=true)
WHERE Queue IS NOT NULL            -- IVR-only / self-service contacts never reached a queue
""")
n_ivr = con.execute(f"""SELECT COUNT(*) FROM read_json('{ROOT.as_posix()}/amazon-connect/data/ctr/*.jsonl.gz',
                     format='newline_delimited', union_by_name=true) WHERE Queue IS NULL""").fetchone()[0]

# 3-4. Interval metrics (Amazon Connect definitions):
#   Contacts queued, handled (connected to agent), abandoned (queued, never connected)
#   AHT = talk + hold + ACW;  ASA = avg queue answer time;  Service level 30s = answered < 30s / handled
interval = con.execute("""
WITH c AS (
    SELECT *, time_bucket(INTERVAL 30 MINUTE, timezone('America/New_York', enqueue_ts)) AS interval_start_local
    FROM contacts
)
SELECT
    CAST(interval_start_local AS DATE)                                       AS date,
    strftime(interval_start_local, '%H:%M')                                  AS interval_start,
    queue,
    COUNT(*)                                                                 AS contacts_queued,
    COUNT(answered_ts)                                                       AS contacts_handled,
    COUNT(*) - COUNT(answered_ts)                                            AS contacts_abandoned,
    SUM(CASE WHEN answered_ts IS NULL AND queue_sec < 10 THEN 1 ELSE 0 END)::INT AS short_abandons,
    SUM(CASE WHEN answered_ts IS NOT NULL AND queue_sec < 30 THEN 1 ELSE 0 END)::INT AS answered_within_30s,
    ROUND(AVG(CASE WHEN answered_ts IS NOT NULL THEN queue_sec END), 1)      AS avg_queue_answer_time,
    MAX(queue_sec)                                                           AS max_queued_time,
    ROUND(AVG(talk_sec), 1)                                                  AS avg_talk,
    ROUND(AVG(hold_sec), 1)                                                  AS avg_hold,
    ROUND(AVG(acw_sec), 1)                                                   AS avg_acw,
    ROUND(AVG(talk_sec + hold_sec + acw_sec), 1)                             AS avg_handle_time,
    ROUND(SUM(CASE WHEN answered_ts IS NOT NULL AND queue_sec < 30 THEN 1 ELSE 0 END)
          / NULLIF(COUNT(answered_ts), 0), 4)                                AS service_level_30s
FROM c
GROUP BY ALL
ORDER BY date, interval_start, queue
""").df()
interval.to_csv(OUT / "interval_report.csv", index=False)

agent = con.execute("""
SELECT CAST(timezone('America/New_York', answered_ts) AS DATE) AS date, agent_username, queue,
       COUNT(*) AS contacts_handled,
       ROUND(AVG(talk_sec + hold_sec + acw_sec), 1) AS aht_sec,
       ROUND(AVG(hold_sec), 1) AS avg_hold_sec,
       ROUND(100.0 * SUM(CASE WHEN hold_sec > 0 THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_contacts_with_hold,
       ROUND(AVG(acw_sec), 1) AS avg_acw_sec,
       ROUND(100.0 * SUM(CASE WHEN disconnect_reason = 'AGENT_DISCONNECT' THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_agent_disconnect
FROM contacts WHERE answered_ts IS NOT NULL
GROUP BY ALL ORDER BY date, queue, agent_username
""").df()
agent.to_csv(OUT / "agent_daily_report.csv", index=False)

# 5. Reconcile to the source interval data
src = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])
src = src[src.date.between("2026-06-22", "2026-06-28")]
interval["date"] = pd.to_datetime(interval.date)
m = src.merge(interval, on=["date", "interval_start", "queue"], how="outer", indicator=True)
checks = {
    "Source intervals with volume missing from CTR report": int(((m._merge == "left_only") & (m.offered > 0)).sum()),
    "Intervals only in CTR report": int((m._merge == "right_only").sum()),
    "Offered vs contacts_queued mismatches": int((m.offered.fillna(0) != m.contacts_queued.fillna(0)).sum()),
    "Handled mismatches": int((m.handled.fillna(0) != m.contacts_handled.fillna(0)).sum()),
    "Abandoned mismatches": int((m.abandoned.fillna(0) != m.contacts_abandoned.fillna(0)).sum()),
    "Answered-in-SLA mismatches": int((m.answered_in_sla.fillna(0) != m.answered_within_30s.fillna(0)).sum()),
}
both = m[m._merge == "both"]
aht_gap = (both.avg_handle_time * both.contacts_handled).sum() / both.contacts_handled.sum() \
          - (both.aht_sec * both.handled).sum() / both.handled.sum()
tot = interval[["contacts_queued", "contacts_handled", "contacts_abandoned", "answered_within_30s"]].sum().astype(int)
lines = ["# CTR reconciliation: week of 2026-06-22\n",
         f"- CTRs read: **{len(con.execute('SELECT * FROM contacts').df()) + n_ivr:,}** "
         f"({n_ivr:,} IVR-only contacts excluded because they never reached a queue)",
         f"- Contacts queued: **{tot.contacts_queued:,}** · handled **{tot.contacts_handled:,}** · "
         f"abandoned **{tot.contacts_abandoned:,}** · service level **{tot.answered_within_30s / tot.contacts_handled:.1%}**",
         f"- Weighted AHT difference vs source: **{aht_gap:+.1f} sec** (CTR durations are whole seconds with randomized talk/hold/ACW splits)\n",
         "| Check | Result |", "|---|---|"]
lines += [f"| {k} | {'✅ 0' if v == 0 else '❌ ' + str(v)} |" for k, v in checks.items()]
(OUT / "reconciliation.md").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
