# Tableau: Service Level & Workforce Dashboard

**Business question:** When and where do we miss service level, and is it a volume problem or a staffing problem?

**Skills shown:** data source joins, calculated fields, LOD expressions, table calculations, parameters, dashboard actions.

> **Status:** This folder has the data source, every calculated field, and a sheet-by-sheet build spec. The `.twbx` workbook is not included because it has to be built in Tableau (Tableau Public is free). Once built, publish it to Tableau Public and add the link to the main README.

## Data source
- **Primary:** `data/raw/interval_volume.csv` (interval grain: 39,312 rows)
- **Relationship:** `data/processed/dim_date.csv` on `date`
- **Faster option:** `data/processed/daily_queue_kpis.csv` (daily grain, 1,638 rows) for the trend sheets

## Calculated fields

```text
// Service Level %   (aggregate ratio: never average a pre-computed %)
SUM([Answered In Sla]) / SUM([Handled])

// Abandon Rate %
SUM([Abandoned]) / SUM([Offered])

// Weighted AHT (sec)
SUM([Aht Sec] * [Handled]) / SUM([Handled])

// Calls per Agent
SUM([Offered]) / SUM([Staffed Agents])

// SL Target  (parameter: [p_SL_Target], float, default 0.80, range 0.5-0.95 step 0.05)
[p_SL_Target]

// SL Met?
IF [Service Level %] >= [p_SL_Target] THEN "Met" ELSE "Missed" END

// Day of Week
DATENAME('weekday', [Date])

// Interval Missed Flag  (row level)
IF [Handled] > 0 AND [Answered In Sla] / [Handled] < [p_SL_Target] THEN 1 ELSE 0 END

// % of Intervals Missed
SUM([Interval Missed Flag]) / COUNT([Interval Missed Flag])

// Queue Share of Daily Volume  (FIXED LOD)
SUM([Offered]) / SUM({ FIXED [Date] : SUM([Offered]) })

// Volume vs Queue Average  (INCLUDE LOD for the reference line)
AVG({ INCLUDE [Date] : SUM([Offered]) })

// Running % of Day  (table calc: compute using Interval Start)
RUNNING_SUM(SUM([Offered])) / TOTAL(SUM([Offered]))

// MoM Volume %  (table calc along Month)
(ZN(SUM([Offered])) - LOOKUP(ZN(SUM([Offered])), -1)) / ABS(LOOKUP(ZN(SUM([Offered])), -1))
```

## Sheets
| # | Sheet | Build |
|---|---|---|
| 1 | **KPI Tiles** | Measure Names / Measure Values: Offered, Service Level %, Abandon Rate %, Weighted AHT. Text mark, large font |
| 2 | **Weekly Volume Trend** | Columns: WEEK(Date) continuous. Rows: SUM(Offered). Color: Queue. Reference line: average per pane |
| 3 | **Arrival Heatmap** | Columns: Day of Week (sorted Mon–Sun). Rows: Interval Start. Color: AVG(Offered), sequential blue. Square marks |
| 4 | **SL Miss Heatmap** | Same layout as 3. Color: % of Intervals Missed, diverging red/green centered on 20% |
| 5 | **SL vs Load** | Columns: Calls per Agent. Rows: Service Level %. Detail: Date, Interval Start. Color: Queue. Reference line at p_SL_Target. Trend line (polynomial, degree 2) |
| 6 | **Monthly SL by Queue** | Columns: MONTH(Date). Rows: Service Level %. Color: SL Met?. Bar marks, sharing a y-axis with p_SL_Target as a reference line |

## Dashboard: "Where are we missing service level?"
- Layout: KPI tiles across the top; Weekly Trend (left) + Monthly SL by Queue (right); Arrival and SL Miss heatmaps side by side underneath; SL vs Load at the bottom.
- **Filters:** Queue (single value dropdown, applied to all sheets), Date range.
- **Parameter control:** show `p_SL_Target` so the viewer can test 80/30 vs 85/30.
- **Actions:** Filter action from Monthly SL bar to all other sheets; highlight action on Queue.
- **Tooltip** on the heatmaps: Offered, Service Level %, Calls per Agent.

## Validation checkpoints
H1 2026 (Jan 1 – Jun 30): Offered **523,995**, Service Level **84.1%**, Abandon Rate **2.27%**, Weighted AHT **459 sec**. These match the Excel workbook and `sql/results.md`.
