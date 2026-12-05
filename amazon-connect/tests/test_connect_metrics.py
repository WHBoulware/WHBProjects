"""Offline tests: botocore Stubber validates each request against the real Amazon Connect API model."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pytest
from botocore.stub import Stubber, ANY

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
import connect_metrics as cm  # noqa: E402

ARN = "arn:aws:connect:us-east-1:123456789012:instance/a1b2c3d4-0000-4000-8000-00000000c0de"
QUEUES = ["q-billing-0001", "q-sales-0003"]


@pytest.fixture
def client():
    return boto3.client("connect", region_name="us-east-1",
                        aws_access_key_id="testing", aws_secret_access_key="testing")


def _result(queue, start_utc, handled, sl):
    return {
        "Dimensions": {"QUEUE": queue},
        "MetricInterval": {"Interval": "THIRTY_MIN", "StartTime": start_utc,
                           "EndTime": start_utc.replace(minute=start_utc.minute + 29)},
        "Collections": [
            {"Metric": {"Name": "CONTACTS_HANDLED"}, "Value": handled},
            {"Metric": {"Name": "SERVICE_LEVEL", "Threshold": [{"Comparison": "LT", "ThresholdValue": 30}]}, "Value": sl},
        ],
    }


def test_historical_paginates_and_converts_to_local_time(client):
    t = datetime(2026, 6, 22, 12, 0, tzinfo=timezone.utc)  # 08:00 America/New_York
    with Stubber(client) as stub:
        stub.add_response("get_metric_data_v2",
                          {"MetricResults": [_result("q-billing-0001", t, 27, 92.6)], "NextToken": "page2"},
                          {"ResourceArn": ARN, "StartTime": ANY, "EndTime": ANY, "Interval": ANY, "Filters": ANY,
                           "Groupings": ["QUEUE"], "Metrics": cm.HISTORICAL_METRICS, "MaxResults": 100})
        stub.add_response("get_metric_data_v2",
                          {"MetricResults": [_result("q-sales-0003", t, 18, 100.0)]},
                          {"ResourceArn": ARN, "StartTime": ANY, "EndTime": ANY, "Interval": ANY, "Filters": ANY,
                           "Groupings": ["QUEUE"], "Metrics": cm.HISTORICAL_METRICS, "MaxResults": 100,
                           "NextToken": "page2"})
        df = cm.historical_queue_metrics(client, ARN, QUEUES, "2026-06-22")
        stub.assert_no_pending_responses()
    assert len(df) == 2
    assert df.interval_start.dt.strftime("%H:%M").tolist() == ["08:00", "08:00"]
    assert df.set_index("queue_id").loc["q-billing-0001", "contacts_handled"] == 27


def test_realtime_snapshot_and_alerts(client):
    collections = lambda vals: [{"Metric": {"Name": m["Name"], "Unit": m["Unit"]}, "Value": v}
                                for m, v in zip(cm.REALTIME_METRICS, vals)]
    resp = {"MetricResults": [
        {"Dimensions": {"Queue": {"Id": "q-billing-0001", "Arn": ARN + "/queue/q-billing-0001"}, "Channel": "VOICE"},
         "Collections": collections([40, 1, 30, 9, 12, 185])},
        {"Dimensions": {"Queue": {"Id": "q-sales-0003", "Arn": ARN + "/queue/q-sales-0003"}, "Channel": "VOICE"},
         "Collections": collections([15, 4, 10, 1, 1, 12])},
    ], "DataSnapshotTime": datetime(2026, 6, 22, 14, 30, tzinfo=timezone.utc)}
    with Stubber(client) as stub:
        stub.add_response("get_current_metric_data", resp,
                          {"InstanceId": "a1b2c3d4", "Filters": {"Queues": QUEUES, "Channels": ["VOICE"]},
                           "Groupings": ["QUEUE"], "CurrentMetrics": cm.REALTIME_METRICS})
        snap = cm.realtime_queue_snapshot(client, "a1b2c3d4", QUEUES)
    alerts = cm.queue_alerts(snap)
    assert len(snap) == 2
    assert any("oldest contact waiting 185s" in a for a in alerts)
    assert any("12 in queue vs 1 available" in a for a in alerts)
    assert not any(a.startswith("q-sales-0003") for a in alerts)
