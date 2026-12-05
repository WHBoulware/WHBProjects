"""Run the CTR stream Lambda against a Kinesis event built from real portfolio CTRs, with S3/CloudWatch stubbed."""
import base64, gzip, json, sys
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

import boto3
from botocore.stub import Stubber, ANY

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "amazon-connect" / "lambda"))
import ctr_stream_processor as fn  # noqa: E402


def kinesis_event(ctrs, extra_raw=()):
    recs = [{"eventID": f"shardId-000:{i}", "kinesis": {"data": base64.b64encode(json.dumps(c).encode()).decode()}}
            for i, c in enumerate(ctrs)]
    recs += [{"eventID": "bad", "kinesis": {"data": base64.b64encode(raw).decode()}} for raw in extra_raw]
    return {"Records": recs}


def test_handler_flattens_filters_and_writes(monkeypatch):
    with gzip.open(ROOT / "amazon-connect/data/ctr/ctr-2026-06-22.jsonl.gz", "rt") as f:
        ctrs = [json.loads(line) for line in islice(f, 300)]
    queued = [c for c in ctrs if c.get("Queue")]
    ivr = len(ctrs) - len(queued)
    dup = dict(queued[0], LastUpdateTimestamp="2026-06-22T23:59:59Z")   # a later version of the same contact
    event = kinesis_event(ctrs + [dup], extra_raw=[b"not json"])

    s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    cw = boto3.client("cloudwatch", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    monkeypatch.setattr(fn, "_s3", s3)
    monkeypatch.setattr(fn, "_cw", cw)
    monkeypatch.setenv("CURATED_BUCKET", "example-connect-curated")

    expected_long = sum(1 for c in queued if c["Queue"]["Duration"] > 120)
    with Stubber(s3) as s3s, Stubber(cw) as cws:
        s3s.add_response("put_object", {}, {"Bucket": "example-connect-curated", "Key": "curated/dt=2026-06-22/req-1.jsonl",
                                             "ContentType": "application/x-ndjson", "Body": ANY})
        cws.add_response("put_metric_data", {}, {"Namespace": "ContactCenter/Queues", "MetricData": [
            {"MetricName": "LongWaitContacts", "Value": expected_long, "Unit": "Count"}]})
        out = fn.handler(event, SimpleNamespace(aws_request_id="req-1"))
        s3s.assert_no_pending_responses(); cws.assert_no_pending_responses()

    assert out["written"] == len(queued)          # duplicate collapsed, IVR-only dropped
    assert out["ivr_only"] == ivr
    assert out["malformed"] == 1
    assert out["days"] == ["2026-06-22"]


def test_flatten_converts_utc_to_local_interval():
    row = fn.flatten({"ContactId": "c1", "Channel": "VOICE",
                      "Queue": {"Name": "Billing", "EnqueueTimestamp": "2026-06-22T12:44:10Z", "Duration": 12},
                      "Agent": {"ConnectedToAgentTimestamp": "2026-06-22T12:44:22Z", "AgentInteractionDuration": 300,
                                "CustomerHoldDuration": 30, "AfterContactWorkDuration": 60}})
    assert (row["date"], row["interval_start"]) == ("2026-06-22", "08:30")   # EDT = UTC-4
    assert row["handle_sec"] == 390 and row["answered_within_30s"]
