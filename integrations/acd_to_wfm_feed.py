"""
Build the ACD historical interval feed for a WFM system (e.g., NICE IEX) from Amazon Connect CTR data,
with the validation a WFM analyst runs before every import.

Why this exists: WFM forecasting is only as good as the history it ingests. Missing intervals, duplicated
records, time zone slips and CT-mapping errors all silently distort the forecast. This job:
  1. Maps Connect queues to WFM contact types (config/queue_ct_map.csv)
  2. Builds a complete grid: every CT x every 30-min interval x every day, zero-filled
  3. Writes a header record, detail records and a trailer with control totals
  4. Validates the file and refuses to publish it if any check fails

Layout: generic pipe-delimited interval feed (H/D/T records). NICE supports Amazon Connect through its own
ACD integrations; this shows the data contract and controls, not an official NICE import format.
Run from repo root:  python integrations/acd_to_wfm_feed.py   (after amazon-connect/ctr_to_intervals.py)
"""
from pathlib import Path
import sys
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "integrations" / "output"; OUT.mkdir(parents=True, exist_ok=True)
START, END = "2026-06-22", "2026-06-28"

ctmap = pd.read_csv(ROOT / "integrations/config/queue_ct_map.csv")
rep = pd.read_csv(ROOT / "amazon-connect/output/interval_report.csv", parse_dates=["date"])
rep = rep.merge(ctmap, left_on="queue", right_on="connect_queue_name", how="left")
unmapped = rep[rep.wfm_ct_id.isna()].queue.unique()

# Full grid so that zero-volume intervals are sent as zeros, not left missing
grid = pd.MultiIndex.from_product([pd.date_range(START, END), pd.date_range("08:00", "19:30", freq="30min").strftime("%H:%M"),
                                   ctmap.wfm_ct_id], names=["date", "interval_start", "wfm_ct_id"]).to_frame(index=False)
rep["talk_total"] = rep.avg_talk * rep.contacts_handled
rep["hold_total"] = rep.avg_hold * rep.contacts_handled
rep["acw_total"] = rep.avg_acw * rep.contacts_handled
rep["asa_total"] = rep.avg_queue_answer_time * rep.contacts_handled
feed = grid.merge(rep, on=["date", "interval_start", "wfm_ct_id"], how="left")
num = ["contacts_queued", "contacts_handled", "contacts_abandoned", "short_abandons", "answered_within_30s",
       "talk_total", "hold_total", "acw_total", "asa_total", "max_queued_time"]
feed[num] = feed[num].fillna(0).round(0).astype(int)

detail = pd.DataFrame({
    "rec": "D",
    "date": feed.date.dt.strftime("%Y%m%d"),
    "interval": feed.interval_start.str.replace(":", ""),
    "ct_id": feed.wfm_ct_id.astype(int),
    "offered": feed.contacts_queued,
    "handled": feed.contacts_handled,
    "abandoned": feed.contacts_abandoned,
    "short_abandoned": feed.short_abandons,
    "in_service_level": feed.answered_within_30s,
    "talk_sec": feed.talk_total,
    "hold_sec": feed.hold_total,
    "acw_sec": feed.acw_total,
    "delay_sec": feed.asa_total,
    "max_delay_sec": feed.max_queued_time,
})

# ---- Validation (fail closed) ----
checks = {
    "all Connect queues mapped to a CT": len(unmapped) == 0,
    "complete grid (days x intervals x CTs)": len(detail) == 7 * 24 * len(ctmap),
    "no duplicate date/interval/CT keys": not detail.duplicated(["date", "interval", "ct_id"]).any(),
    "handled + abandoned = offered": (detail.handled + detail.abandoned == detail.offered).all(),
    "in-SL <= handled": (detail.in_service_level <= detail.handled).all(),
    "no negative values": (detail.drop(columns=["rec", "date", "interval"]) >= 0).all().all(),
    "control total matches CTR report": detail.offered.sum() == int(rep.contacts_queued.sum()),
    "no intervals outside hours of operation": rep.interval_start.between("08:00", "19:30").all(),
}
for k, ok in checks.items():
    print(f"{'PASS' if ok else 'FAIL'}  {k}")
if not all(checks.values()):
    sys.exit("Feed NOT published: fix the failed checks above.")

fname = OUT / f"acd_interval_feed_{START.replace('-', '')}_{END.replace('-', '')}.txt"
header = f"H|CONNECT_TO_WFM|{START.replace('-', '')}|{END.replace('-', '')}|30|America/New_York"
trailer = f"T|{len(detail)}|{detail.offered.sum()}|{detail.handled.sum()}|{detail.abandoned.sum()}"
with open(fname, "w") as f:
    f.write(header + "\n")
    f.write("|".join(detail.columns) + "\n")
    detail.to_csv(f, sep="|", index=False, header=False)
    f.write(trailer + "\n")
print(f"\nPublished {fname.relative_to(ROOT)}: {len(detail)} detail records, trailer: {trailer}")
