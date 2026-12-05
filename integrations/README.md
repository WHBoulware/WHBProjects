# System Integration: Amazon Connect ↔ NICE IEX ↔ Reporting

A WFM team is only as good as the data moving between its systems. If the ACD feed drops intervals, the forecast learns the wrong pattern. If a logon is mistyped, an agent shows 0% adherence. If time zones slip, every interval is off by four hours. This folder covers the data contracts and controls that sit between the systems.

## Architecture

```mermaid
flowchart LR
    subgraph AC[Amazon Connect]
        CF[Contact flows / queues]
        CTR[Contact Trace Records]
        AE[Agent Event Stream]
        API[GetMetricDataV2<br/>GetCurrentMetricData]
    end
    subgraph AWS[AWS data platform]
        KDS[Kinesis Data Streams]
        L[Lambda<br/>ctr_stream_processor]
        FH[Kinesis Firehose]
        S3[(S3 data lake<br/>raw + curated)]
        ATH[Athena]
        CW[CloudWatch alarms]
    end
    subgraph WFM[NICE IEX WFM]
        FC[Forecast & staffing]
        SCH[Schedules]
        RTA[Real-time adherence]
    end
    subgraph BI[Reporting]
        PBI[Power BI / Tableau / QuickSight]
        PY[Python / SQL analysis]
    end
    CF --> CTR --> KDS
    AE --> KDS
    KDS --> L --> S3
    KDS --> FH --> S3
    L --> CW
    S3 --> ATH --> PBI
    S3 --> PY
    API --> PY
    S3 -- "ACD interval feed<br/>(acd_to_wfm_feed.py)" --> FC
    AE -- "agent states" --> RTA
    SCH -- "schedule export" --> PY
    FC -- "forecast/staffing export" --> PY
    PY -- "roster audit<br/>(roster_audit.py)" --> WFM
```

## Components in this portfolio

| Integration point | File | What it does | Verified how |
|---|---|---|---|
| CTR stream → curated S3 | [`../amazon-connect/lambda/ctr_stream_processor.py`](../amazon-connect/lambda/ctr_stream_processor.py) | Decodes Kinesis records, drops IVR-only contacts, dedupes CTR updates, flattens to local-time intervals, writes JSONL to S3, publishes a long-wait CloudWatch metric | pytest with a real CTR batch; S3 and CloudWatch calls validated by botocore Stubber |
| CTR data lake → reporting | [`../amazon-connect/athena/ctr_reporting.sql`](../amazon-connect/athena/ctr_reporting.sql), [`../amazon-connect/ctr_to_intervals.py`](../amazon-connect/ctr_to_intervals.py) | Athena table with partition projection, interval and agent reports | DuckDB version run and reconciled to source: 0 mismatches ([reconciliation](../amazon-connect/output/reconciliation.md)). Athena SQL not run against AWS |
| Connect API → dashboards | [`../amazon-connect/api/connect_metrics.py`](../amazon-connect/api/connect_metrics.py) | Interval history and live queue snapshot plus real-time alert rules | pytest with botocore Stubber (requests validated against the Connect API model) |
| Connect → IEX history | [`acd_to_wfm_feed.py`](acd_to_wfm_feed.py) | Queue→CT mapping, zero-filled interval grid, header/trailer control totals, 8 fail-closed checks | Runs in CI; [output feed](output/) |
| IEX ↔ Connect roster | [`roster_audit.py`](roster_audit.py) | Finds blank, duplicate, case-mismatched and orphaned logons and MU/routing mismatches, and counts the contacts IEX can't credit | Catches all 6 seeded defects: [audit](output/roster_audit.md) |
| IEX schedules + Connect states | [`../nice-iex/reports/adherence_report.py`](../nice-iex/reports/adherence_report.py) | Rebuilds RTA adherence and conformance minute by minute | [output](../nice-iex/output/) |
| IEX forecast + Connect actuals | [`../nice-iex/reports/forecast_vs_actual.py`](../nice-iex/reports/forecast_vs_actual.py) | Forecast accuracy and root cause of SL misses (forecast vs. schedule vs. staffing) | [output](../nice-iex/output/) |

## Config (mapping tables an admin maintains)
- [`config/queue_ct_map.csv`](config/queue_ct_map.csv): Connect queue → IEX contact type → management unit
- [`../nice-iex/config/activity_state_map.csv`](../nice-iex/config/activity_state_map.csv): IEX activity code → Connect agent status, and whether it counts as worked time

## Gotchas handled
- **Time zones:** CTRs and agent events are UTC. All reporting buckets on the center's local time (America/New_York), including across DST.
- **Interval attribution:** queue metrics are bucketed by *enqueue* time, not call start, matching how Connect reports queue intervals.
- **CTR updates:** Connect can emit a CTR more than once as it's updated, so keep the latest version per `ContactId`.
- **IVR-only contacts:** contacts that never queue (self-service) are excluded from queue metrics but still counted.
- **Zero intervals:** WFM history needs explicit zeros. A missing row is not the same as no calls.
- **Agent status vs. contact state:** a Connect agent stays in *Available* while on a contact, so "Open" in IEX maps to Available.

> All data is synthetic. File layouts for IEX are modeled on typical report fields, not an official NICE specification.
