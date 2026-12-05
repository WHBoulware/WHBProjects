"""
AWS Lambda: process Amazon Connect CTRs from the Kinesis data stream in near real time.

Connect instance > Data streaming > Kinesis Data Stream > THIS LAMBDA > S3 (curated, flattened JSONL)
                                                                       > CloudWatch metric (long waits)

For each batch it:
  * decodes the base64 Kinesis payloads and skips malformed records (logged, never fatal)
  * drops IVR-only contacts (no Queue) and keeps the latest version of each ContactId in the batch
  * flattens each CTR to a reporting row (local date/interval, queue, talk/hold/ACW, handled flag)
  * writes the rows to s3://$CURATED_BUCKET/curated/dt=YYYY-MM-DD/<request-id>.jsonl
  * publishes a CloudWatch count of contacts that waited longer than $LONG_WAIT_SEC

Env vars: CURATED_BUCKET (required), LONG_WAIT_SEC (default 120)
IAM: s3:PutObject on the bucket, cloudwatch:PutMetricData.
Tested locally with a synthetic Kinesis event and botocore Stubber (tests/test_lambda.py).
"""
from __future__ import annotations
import base64, json, logging, os
from datetime import datetime
from zoneinfo import ZoneInfo
import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)
TZ = ZoneInfo("America/New_York")
_s3 = _cw = None


def clients():
    global _s3, _cw
    if _s3 is None:
        _s3, _cw = boto3.client("s3"), boto3.client("cloudwatch")
    return _s3, _cw


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def flatten(ctr: dict) -> dict | None:
    q = ctr.get("Queue")
    if not q:                                        # IVR-only / self-service contact
        return None
    agent = ctr.get("Agent") or {}
    enq = _ts(q["EnqueueTimestamp"]).astimezone(TZ)
    bucket = enq.replace(minute=enq.minute - enq.minute % 30, second=0, microsecond=0)
    handled = agent.get("ConnectedToAgentTimestamp") is not None
    talk, hold, acw = (agent.get(k, 0) or 0 for k in
                       ("AgentInteractionDuration", "CustomerHoldDuration", "AfterContactWorkDuration"))
    return {
        "contact_id": ctr["ContactId"],
        "date": enq.date().isoformat(),
        "interval_start": bucket.strftime("%H:%M"),
        "queue": q["Name"],
        "channel": ctr.get("Channel"),
        "queue_sec": q.get("Duration", 0),
        "handled": handled,
        "answered_within_30s": handled and q.get("Duration", 0) < 30,
        "agent_username": agent.get("Username"),
        "talk_sec": talk, "hold_sec": hold, "acw_sec": acw,
        "handle_sec": talk + hold + acw if handled else None,
        "disconnect_reason": ctr.get("DisconnectReason"),
        "last_update": ctr.get("LastUpdateTimestamp"),
    }


def handler(event, context):
    s3, cw = clients()
    bucket = os.environ["CURATED_BUCKET"]
    long_wait = int(os.environ.get("LONG_WAIT_SEC", "120"))

    latest, bad, ivr = {}, 0, 0
    for rec in event.get("Records", []):
        try:
            ctr = json.loads(base64.b64decode(rec["kinesis"]["data"]))
        except (KeyError, ValueError) as e:
            bad += 1
            log.warning("Skipping malformed record %s: %s", rec.get("eventID"), e)
            continue
        row = flatten(ctr)
        if row is None:
            ivr += 1
            continue
        prev = latest.get(row["contact_id"])
        if prev is None or (row["last_update"] or "") >= (prev["last_update"] or ""):
            latest[row["contact_id"]] = row

    by_day: dict[str, list[dict]] = {}
    for row in latest.values():
        by_day.setdefault(row["date"], []).append(row)
    for day, rows in by_day.items():
        key = f"curated/dt={day}/{context.aws_request_id}.jsonl"
        s3.put_object(Bucket=bucket, Key=key, ContentType="application/x-ndjson",
                      Body="\n".join(json.dumps(r) for r in rows).encode())

    long_waits = sum(1 for r in latest.values() if r["queue_sec"] > long_wait)
    if latest:
        cw.put_metric_data(Namespace="ContactCenter/Queues", MetricData=[
            {"MetricName": "LongWaitContacts", "Value": long_waits, "Unit": "Count"}])

    summary = {"records": len(event.get("Records", [])), "written": len(latest), "ivr_only": ivr,
               "malformed": bad, "long_waits": long_waits, "days": sorted(by_day)}
    log.info(json.dumps(summary))   # log what actually happened, so failures show their real cause
    return summary
