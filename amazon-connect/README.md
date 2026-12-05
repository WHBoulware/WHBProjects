# Amazon Connect Reporting

One week (Jun 22–28, 2026) of synthetic Amazon Connect data in Connect's own formats: 19,328 contact trace records and the Billing team's agent event stream for Monday. It's generated from the same interval data as the rest of the portfolio, so CTR-based reporting reconciles to the other projects exactly.

## What's here

| Path | Description |
|---|---|
| `data/ctr/ctr-YYYY-MM-DD.jsonl.gz` | CTRs as Kinesis Firehose lands them in S3: gzip, newline-delimited JSON, nested `Queue` / `Agent` structs, UTC timestamps (format version 2017-03-10). Includes IVR-only contacts that never queue |
| `data/agent_events/` | Agent Event Stream (`LOGIN`, `STATE_CHANGE`, `LOGOUT`; version 2019-05-25), used for adherence in [`../nice-iex`](../nice-iex) |
| `data/connect_users.csv` | User export (username, routing profile, hierarchy), used by the roster audit |
| [`ctr_to_intervals.py`](ctr_to_intervals.py) | DuckDB pipeline: flatten CTRs → 30-min interval report + agent daily report → reconcile to source |
| [`athena/ctr_reporting.sql`](athena/ctr_reporting.sql) | Athena DDL (JSON SerDe, partition projection), a dedup view, and interval, agent and abandon-curve reports |
| [`api/connect_metrics.py`](api/connect_metrics.py) | boto3: `GetMetricDataV2` interval history (paginated, local time zone) and `GetCurrentMetricData` live wallboard with alert rules |
| [`lambda/ctr_stream_processor.py`](lambda/ctr_stream_processor.py) | Real-time CTR stream processor: Kinesis → curated S3 + CloudWatch long-wait metric |
| `tests/` | pytest suite for the API module and the Lambda |
| `output/` | `interval_report.csv`, `agent_daily_report.csv`, [`reconciliation.md`](output/reconciliation.md) |

## Metric definitions used
| Metric | Definition (Amazon Connect) |
|---|---|
| Contacts queued | Contacts with a `Queue.EnqueueTimestamp` in the interval |
| Contacts handled | Queued contacts with `Agent.ConnectedToAgentTimestamp` |
| Contacts abandoned | Queued, never connected to an agent |
| AHT | `AgentInteractionDuration + CustomerHoldDuration + AfterContactWorkDuration` |
| Avg queue answer time (ASA) | Mean `Queue.Duration` for handled contacts |
| Service level (30s) | Handled within 30 s of enqueue ÷ handled |

## Results
Reconciliation for the week ([full report](output/reconciliation.md)): **18,411** contacts queued, **17,994** handled, **417** abandoned, **84.7%** service level. Offered, handled, abandoned and in-SL counts match the source interval data with **0 mismatches** across all 504 interval/queue rows.

## Verification status
- **Run and verified:** CTR generation, the DuckDB pipeline and reconciliation, and the pytest suite (botocore `Stubber` validates every Connect, S3 and CloudWatch request against AWS's service models).
- **Not run against AWS:** the Athena SQL and live API calls. There's no AWS account behind this portfolio. Metric names follow the Connect API docs; confirm them against your instance before relying on them.

```bash
python amazon-connect/generate_ctr.py
python amazon-connect/ctr_to_intervals.py
python -m pytest amazon-connect/tests
```
