// =====================================================================
// Power Query (M): load the portfolio data straight from GitHub
// In Power BI Desktop: Home > Transform data > New Source > Blank Query >
// Advanced Editor, paste ONE query block per new query, and name it as shown.
// =====================================================================

// ---- Query name: BaseUrl  (text parameter) ----
"https://raw.githubusercontent.com/WHBoulware/WHBProjects/main/data/"

// ---- Query name: fact_interval ----
let
    Source   = Csv.Document(Web.Contents(BaseUrl & "raw/interval_volume.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed    = Table.TransformColumnTypes(Promoted, {
                 {"date", type date}, {"interval_start", type time}, {"queue", type text},
                 {"offered", Int64.Type}, {"handled", Int64.Type}, {"abandoned", Int64.Type},
                 {"aht_sec", type number}, {"answered_in_sla", Int64.Type}, {"staffed_agents", Int64.Type}}),
    // Store total handle seconds so AHT can be re-aggregated correctly (weighted, not an average of averages)
    AddHandle = Table.AddColumn(Typed, "handle_sec", each [aht_sec] * [handled], type number),
    Removed   = Table.RemoveColumns(AddHandle, {"aht_sec"})
in
    Removed

// ---- Query name: fact_agent_daily ----
let
    Source   = Csv.Document(Web.Contents(BaseUrl & "raw/agent_daily.csv"), [Delimiter = ",", Encoding = 65001]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed    = Table.TransformColumnTypes(Promoted, {
                 {"date", type date}, {"agent_id", Int64.Type}, {"calls_handled", Int64.Type},
                 {"aht_sec", type number}, {"adherence_pct", type number}, {"csat_avg", type number},
                 {"qa_score", type number}}),
    AddHandle = Table.AddColumn(Typed, "handle_sec", each [aht_sec] * [calls_handled], type number)
in
    AddHandle

// ---- Query name: dim_agent ----
let
    Source   = Csv.Document(Web.Contents(BaseUrl & "raw/agents.csv"), [Delimiter = ",", Encoding = 65001]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed    = Table.TransformColumnTypes(Promoted, {
                 {"agent_id", Int64.Type}, {"agent_name", type text}, {"team", type text},
                 {"site", type text}, {"supervisor", type text}, {"hire_date", type date}}),
    Tenure   = Table.AddColumn(Typed, "tenure_band", each
                 let yrs = Duration.Days(#date(2026, 6, 30) - [hire_date]) / 365.25 in
                 if yrs < 1 then "< 1 yr" else if yrs < 3 then "1-3 yrs" else "3+ yrs", type text)
in
    Tenure

// ---- Query name: dim_queue ----
let
    Source = #table(type table [queue = text, queue_group = text, sl_target = number],
             {{"Billing", "Customer Care", 0.80}, {"Tech Support", "Customer Care", 0.80}, {"Sales", "Revenue", 0.85}})
in
    Source

// ---- Query name: dim_date  (generated, no file needed) ----
let
    StartDate = #date(2025, 1, 1),
    EndDate   = #date(2026, 6, 30),
    Dates     = List.Dates(StartDate, Duration.Days(EndDate - StartDate) + 1, #duration(1, 0, 0, 0)),
    T         = Table.FromList(Dates, Splitter.SplitByNothing(), {"date"}, null, ExtraValues.Error),
    Typed     = Table.TransformColumnTypes(T, {{"date", type date}}),
    AddCols   = Table.AddColumn(
                  Table.AddColumn(
                    Table.AddColumn(
                      Table.AddColumn(Typed, "year", each Date.Year([date]), Int64.Type),
                    "month", each Date.ToText([date], "yyyy-MM"), type text),
                  "day_name", each Date.DayOfWeekName([date]), type text),
                "day_of_week", each Date.DayOfWeek([date], Day.Monday) + 1, Int64.Type),
    Weekend   = Table.AddColumn(AddCols, "is_weekend", each [day_of_week] >= 6, type logical)
in
    Weekend
