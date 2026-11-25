# Power BI: Contact Center Performance Report

**Business question:** Are we hitting service level, and where is the staffing plan falling short?

**Skills shown:** Power Query (M), star-schema data modeling, DAX (time intelligence, weighted averages, RANKX, dynamic titles), report design.

> **Status:** This folder has the full model definition (M queries, relationships, DAX measures, page layout). The `.pbix` is not included because it has to be built in Power BI Desktop (Windows). Follow the steps below; it takes about 30 minutes. The checkpoints at the end let you confirm the numbers match the Python and SQL results.

## Files
| File | What it is |
|---|---|
| `power_query.m` | One M query per table. Loads the CSVs directly from this GitHub repo, so no local files are needed |
| `measures.dax` | 25+ measures, grouped by topic |

## Data model (star schema)

```mermaid
erDiagram
    dim_date ||--o{ fact_interval : date
    dim_date ||--o{ fact_agent_daily : date
    dim_queue ||--o{ fact_interval : queue
    dim_agent ||--o{ fact_agent_daily : agent_id
    fact_interval {
        date date
        time interval_start
        text queue
        int offered
        int handled
        int abandoned
        int answered_in_sla
        int staffed_agents
        number handle_sec
    }
    fact_agent_daily {
        date date
        int agent_id
        int calls_handled
        number aht_sec
        number adherence_pct
        number csat_avg
        number qa_score
    }
    dim_queue {
        text queue
        text queue_group
        number sl_target
    }
    dim_agent {
        int agent_id
        text agent_name
        text team
        text site
        text supervisor
        date hire_date
        text tenure_band
    }
    dim_date {
        date date
        int year
        text month
        text day_name
        bool is_weekend
    }
```

## Build steps
1. **Get data:** Transform data > New Source > Blank Query. Create `BaseUrl`, then each query in `power_query.m`. Close & Apply.
2. **Model view:** create the four relationships above (many-to-one, single direction). Mark `dim_date` as the date table (Table tools > Mark as date table > `date`).
3. **Measures:** create a table named `_Measures` (Enter data > empty) and add each measure from `measures.dax`. Set formats: `%` measures to Percentage (1 dp), counts to Whole number with separator.
4. **Build the pages:**

| Page | Visuals |
|---|---|
| **1. Executive Overview** | Card row: Calls Offered, Service Level %, Abandon Rate %, AHT (mm:ss), Occupancy %. Line chart: Calls Offered + Calls Offered 4wk Avg by date. Clustered column: Service Level % vs SL Target by month. Slicers: queue, month. Title text box bound to `Report Title` |
| **2. Intraday & Staffing** | Matrix: rows `interval_start`, columns `day_name`, values Calls Offered (background color scale = heatmap). Scatter: Occupancy % (x) vs Service Level % (y) by date, legend queue |
| **3. Agent Scorecard** | Table: agent_name, team, Agent Calls, Agent AHT, Adherence %, CSAT, QA Score, Agent CSAT Rank, with conditional formatting on Adherence % (< 88% red). Scatter: Adherence % vs CSAT per agent. Card: Agents Below Adherence Target |

5. Turn on **Drill through** from the Executive page (month) to the Intraday page.

## Validation checkpoints (should match Python/SQL/Excel)
Filter `dim_date[date]` to Jan 1 – Jun 30, 2026:

| Measure | All queues | Billing | Tech Support | Sales |
|---|---|---|---|---|
| Calls Offered | 523,995 | 247,004 | 178,842 | 98,149 |
| Service Level % | 84.1% | 83.1% | 82.5% | 89.9% |
| AHT (sec) | 459 | 404 | 587 | 366 |

Calls YoY % (H1 2026 vs H1 2025): Tech Support +11.4%, Billing +5.5%, Sales +2.2%.
