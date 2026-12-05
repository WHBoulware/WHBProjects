"""
Pull Amazon Connect queue metrics through the API (boto3).

  historical_queue_metrics()  -> GetMetricDataV2: 30-minute interval history per queue
  realtime_queue_snapshot()   -> GetCurrentMetricData: live wallboard numbers per queue
  queue_alerts()              -> simple real-time alert rules on top of the snapshot

Usage (needs AWS credentials with connect:GetMetricDataV2 / connect:GetCurrentMetricData):
  python amazon-connect/api/connect_metrics.py --instance-id <id> --queues <qid> <qid> --date 2026-06-22

Tested offline with botocore Stubber (tests/test_connect_metrics.py), which validates every request
against the Connect service model shipped with botocore. Not run against a live Connect instance.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import boto3
import pandas as pd

TZ = "America/New_York"

HISTORICAL_METRICS = [
    {"Name": "CONTACTS_QUEUED"},
    {"Name": "CONTACTS_HANDLED"},
    {"Name": "CONTACTS_ABANDONED"},
    {"Name": "AVG_HANDLE_TIME"},
    {"Name": "AVG_QUEUE_ANSWER_TIME"},
    {"Name": "SERVICE_LEVEL", "Threshold": [{"Comparison": "LT", "ThresholdValue": 30}]},
]

REALTIME_METRICS = [
    {"Name": "AGENTS_ONLINE", "Unit": "COUNT"},
    {"Name": "AGENTS_AVAILABLE", "Unit": "COUNT"},
    {"Name": "AGENTS_ON_CONTACT", "Unit": "COUNT"},
    {"Name": "AGENTS_AFTER_CONTACT_WORK", "Unit": "COUNT"},
    {"Name": "CONTACTS_IN_QUEUE", "Unit": "COUNT"},
    {"Name": "OLDEST_CONTACT_AGE", "Unit": "SECONDS"},
]


def instance_arn(client, instance_id: str) -> str:
    return client.describe_instance(InstanceId=instance_id)["Instance"]["Arn"]


def historical_queue_metrics(client, instance_arn: str, queue_ids: list[str], day: str) -> pd.DataFrame:
    """One local day of 30-minute interval metrics per queue (GetMetricDataV2, paginated)."""
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(TZ))
    params = dict(
        ResourceArn=instance_arn,
        StartTime=start,
        EndTime=start + timedelta(days=1),
        Interval={"TimeZone": TZ, "IntervalPeriod": "THIRTY_MIN"},
        Filters=[{"FilterKey": "QUEUE", "FilterValues": queue_ids},
                 {"FilterKey": "CHANNEL", "FilterValues": ["VOICE"]}],
        Groupings=["QUEUE"],
        Metrics=HISTORICAL_METRICS,
        MaxResults=100,
    )
    rows, token = [], None
    while True:
        resp = client.get_metric_data_v2(**params, **({"NextToken": token} if token else {}))
        for result in resp.get("MetricResults", []):
            row = {"queue_id": result["Dimensions"].get("QUEUE"),
                   "interval_start": result["MetricInterval"]["StartTime"]}
            for col in result["Collections"]:
                row[col["Metric"]["Name"].lower()] = col.get("Value")
            rows.append(row)
        token = resp.get("NextToken")
        if not token:
            break
    df = pd.DataFrame(rows)
    if not df.empty:
        df["interval_start"] = pd.to_datetime(df.interval_start, utc=True).dt.tz_convert(TZ)
        df = df.sort_values(["interval_start", "queue_id"]).reset_index(drop=True)
    return df


def realtime_queue_snapshot(client, instance_id: str, queue_ids: list[str]) -> pd.DataFrame:
    """Live queue/agent counts (GetCurrentMetricData), one row per queue."""
    rows, token = [], None
    while True:
        kwargs = dict(InstanceId=instance_id, Filters={"Queues": queue_ids, "Channels": ["VOICE"]},
                      Groupings=["QUEUE"], CurrentMetrics=REALTIME_METRICS)
        if token:
            kwargs["NextToken"] = token
        resp = client.get_current_metric_data(**kwargs)
        for result in resp.get("MetricResults", []):
            row = {"queue_id": result["Dimensions"]["Queue"]["Id"]}
            for col in result["Collections"]:
                row[col["Metric"]["Name"].lower()] = col.get("Value", 0)
            rows.append(row)
        token = resp.get("NextToken")
        if not token:
            break
    return pd.DataFrame(rows)


def queue_alerts(snapshot: pd.DataFrame, max_oldest_sec: int = 120, max_calls_per_available: float = 3.0) -> list[str]:
    """Real-time analyst alert rules: long waits, or queue depth far above available agents."""
    alerts = []
    for r in snapshot.itertuples(index=False):
        if r.oldest_contact_age > max_oldest_sec:
            alerts.append(f"{r.queue_id}: oldest contact waiting {r.oldest_contact_age:.0f}s (> {max_oldest_sec}s)")
        if r.contacts_in_queue and r.contacts_in_queue / max(r.agents_available, 1) > max_calls_per_available:
            alerts.append(f"{r.queue_id}: {r.contacts_in_queue:.0f} in queue vs {r.agents_available:.0f} available agents")
        if r.agents_online and r.agents_after_contact_work / r.agents_online > 0.25:
            alerts.append(f"{r.queue_id}: {r.agents_after_contact_work:.0f} of {r.agents_online:.0f} agents in ACW (>25%)")
    return alerts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--instance-id", required=True)
    ap.add_argument("--queues", nargs="+", required=True)
    ap.add_argument("--date", required=True, help="local date, YYYY-MM-DD")
    ap.add_argument("--region", default="us-east-1")
    a = ap.parse_args()
    c = boto3.client("connect", region_name=a.region)
    hist = historical_queue_metrics(c, instance_arn(c, a.instance_id), a.queues, a.date)
    hist.to_csv(f"connect_interval_metrics_{a.date}.csv", index=False)
    snap = realtime_queue_snapshot(c, a.instance_id, a.queues)
    print(snap.to_string(index=False))
    print("\n".join(queue_alerts(snap)) or "No alerts")
