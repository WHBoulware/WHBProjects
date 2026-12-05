# NICE IEX WFM Reporting

Monday morning, Billing missed service level in 10 of 24 intervals. Was the forecast wrong, was the schedule short, or did people just not show up as planned? These reports answer that by joining NICE IEX exports to Amazon Connect actuals.

## Data (synthetic, week of Jun 22, 2026)
| File | Contents |
|---|---|
| `data/iex_forecast_staffing_export.csv` | 30-min forecast contacts, forecast AHT, required open, scheduled open and net staffing per CT. The forecast is a 4-week weighted same-day/interval average (40/30/20/10) built from real history in this repo, with Erlang C required staffing at 80/30 |
| `data/iex_schedule_detail_2026-06-22.csv` | Schedule segments (Open, Break, Lunch, Meeting, Training) for the 50-agent Billing MU |
| `data/iex_agent_roster.csv` | IEX agent ID ↔ ACD logon ↔ MU, with six deliberate data-quality defects for the [roster audit](../integrations/roster_audit.py) |
| `config/activity_state_map.csv` | IEX activity code → Connect agent status mapping |

> Layouts are modeled on fields typically found in IEX forecast, staffing and schedule reports. They aren't an official NICE file format, since real exports depend on report configuration.

## Reports

### 1. Forecast accuracy & intraday performance: [`reports/forecast_vs_actual.py`](reports/forecast_vs_actual.py)
Compares the IEX plan to Connect actuals by interval. It also recalculates required staff on the *actual* volume and AHT, which separates a forecast miss from a scheduling or attendance miss.

| CT | Weekly volume vs. forecast | Interval WAPE | AHT vs. forecast |
|---|---|---|---|
| Billing | −4.9% | 12.5% | +0.5% |
| Tech Support | +1.2% | 15.5% | −0.7% |
| Sales | +0.4% | 19.6% | −0.8% |

Each interval that missed SL is tagged with a driver. Most misses this week trace to **staffing** (fewer agents logged in than scheduled), not to the forecast.

![Intraday](../images/iex_intraday_billing.png)

Outputs: [`forecast_accuracy_daily.csv`](output/forecast_accuracy_daily.csv), [`intraday_performance.csv`](output/intraday_performance.csv)

### 2. Schedule adherence & conformance: [`reports/adherence_report.py`](reports/adherence_report.py)
Rebuilds IEX real-time adherence from the Connect agent event stream: state intervals → 1-minute grid → compare to the scheduled activity → adherence, conformance, and exceptions of 5+ minutes.

Billing MU, Monday: **95.3% adherence**, **95.6% conformance**, 3 of 50 agents under 90%. The lowest scorer is an agent whose IEX logon is shared with another agent, which is exactly the kind of problem the roster audit exists to catch.

![Adherence](../images/iex_adherence_by_agent.png)
![Schedule vs actual](../images/iex_schedule_vs_actual.png)

Outputs: [`adherence_by_agent.csv`](output/adherence_by_agent.csv), [`adherence_exceptions.csv`](output/adherence_exceptions.csv)

```bash
python nice-iex/generate_iex_data.py
python nice-iex/reports/forecast_vs_actual.py    # needs amazon-connect/ctr_to_intervals.py output
python nice-iex/reports/adherence_report.py
```
