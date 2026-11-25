"""Builds excel/contact_center_kpi_workbook.xlsx: formula-driven KPI summary, Erlang C calculator, charts.
Run from repo root: python excel/build_workbook.py
"""
from pathlib import Path
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.chart import LineChart, BarChart, Reference
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

ROOT = Path(__file__).resolve().parents[1]
iv = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])
iv = iv[iv.date >= "2026-01-01"]
iv["aht_x_handled"] = iv.aht_sec * iv.handled
d = (iv.groupby(["date", "queue"]).agg(offered=("offered", "sum"), handled=("handled", "sum"),
     abandoned=("abandoned", "sum"), in_sla=("answered_in_sla", "sum"),
     handle_sec=("aht_x_handled", "sum")).reset_index())
d["handle_sec"] = d.handle_sec.round(0)

F = "Arial"
H_FILL = PatternFill("solid", fgColor="1F4E78")
H_FONT = Font(name=F, bold=True, color="FFFFFF")
INPUT = Font(name=F, color="0000FF")
YELLOW = PatternFill("solid", fgColor="FFFF00")
BASE = Font(name=F)
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)

def header(ws, row, values, col=1):
    for i, v in enumerate(values):
        c = ws.cell(row, col + i, v); c.fill, c.font = H_FILL, H_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

wb = Workbook()

# ---------------- README ----------------
ws = wb.active; ws.title = "README"
lines = [
    ("Contact Center KPI Workbook (synthetic data, Jan-Jun 2026)", Font(name=F, bold=True, size=14)),
    ("", BASE),
    ("Tabs", Font(name=F, bold=True)),
    ("Data - daily totals by queue (source rows; Month column is a formula)", BASE),
    ("KPI Summary - SUMIFS-driven monthly KPIs, conditional formatting vs targets, charts", BASE),
    ("Erlang C - staffing calculator: enter volume, AHT and targets; required agents are calculated", BASE),
    ("", BASE),
    ("Legend", Font(name=F, bold=True)),
    ("Blue text on yellow = input you can change. Black text = formula. No hardcoded results.", BASE),
    ("Change the Queue dropdown or targets on KPI Summary, or the inputs on Erlang C, and everything recalculates.", BASE),
    ("", BASE),
    ("Source: data/generate_data.py in this repository (fictional data, seeded).", BASE),
]
for i, (t, f) in enumerate(lines, 1):
    ws.cell(i, 1, t).font = f
ws.column_dimensions["A"].width = 110

# ---------------- Data ----------------
ws = wb.create_sheet("Data")
cols = ["Date", "Month", "Queue", "Offered", "Handled", "Abandoned", "Answered in SLA", "Handle Time (sec)"]
header(ws, 1, cols)
for r, row in enumerate(d.itertuples(index=False), 2):
    ws.cell(r, 1, row.date.to_pydatetime()).number_format = "yyyy-mm-dd"
    ws.cell(r, 2, f'=TEXT(A{r},"yyyy-mm")')
    ws.cell(r, 3, row.queue)
    for j, v in enumerate([row.offered, row.handled, row.abandoned, row.in_sla, row.handle_sec], 4):
        ws.cell(r, j, int(v)).number_format = "#,##0"
    for j in range(1, 9): ws.cell(r, j).font = BASE
LAST = len(d) + 1
for c, w in zip("ABCDEFGH", [12, 10, 14, 11, 11, 12, 16, 18]): ws.column_dimensions[c].width = w
ws.freeze_panes = "A2"; ws.auto_filter.ref = f"A1:H{LAST}"

# ---------------- KPI Summary ----------------
ws = wb.create_sheet("KPI Summary")
ws["A1"] = "Monthly KPI Summary"; ws["A1"].font = Font(name=F, bold=True, size=14)
ws["A3"], ws["A4"], ws["A5"] = "Queue", "Service level target", "Abandon rate target"
for c in ("A3", "A4", "A5"): ws[c].font = Font(name=F, bold=True)
ws["B3"], ws["B4"], ws["B5"] = "All", 0.80, 0.03
for c in ("B3", "B4", "B5"): ws[c].font, ws[c].fill, ws[c].border = INPUT, YELLOW, BOX
ws["B4"].number_format = ws["B5"].number_format = "0.0%"
ws["B4"].comment = Comment("Assumption: 80% of calls answered within 30 seconds (common industry 80/30 goal).", "Portfolio")
dv = DataValidation(type="list", formula1='"All,Billing,Tech Support,Sales"', allow_blank=False)
ws.add_data_validation(dv); dv.add("B3")
ws["C3"] = "<- pick a queue"; ws["C3"].font = Font(name=F, italic=True, color="808080")

hdr = ["Month", "Offered", "Handled", "Abandoned", "Answered in SLA", "Service Level", "Abandon Rate", "AHT (sec)", "MoM Volume Change"]
header(ws, 7, hdr)
months = sorted(d.date.dt.strftime("%Y-%m").unique())
rng = lambda col: f"Data!${col}$2:${col}${LAST}"
qcrit = f'IF($B$3="All","*",$B$3)'
for i, m in enumerate(months):
    r = 8 + i
    ws.cell(r, 1, m).font = BASE
    for j, col in enumerate(["D", "E", "F", "G"], 2):
        ws.cell(r, j, f'=SUMIFS({rng(col)},{rng("B")},$A{r},{rng("C")},{qcrit})').number_format = "#,##0"
    ws.cell(r, 6, f"=IFERROR(E{r}/C{r},0)").number_format = "0.0%"
    ws.cell(r, 7, f"=IFERROR(D{r}/B{r},0)").number_format = "0.00%"
    ws.cell(r, 8, f'=IFERROR(SUMIFS({rng("H")},{rng("B")},$A{r},{rng("C")},{qcrit})/C{r},0)').number_format = "0"
    ws.cell(r, 9, "" if i == 0 else f"=IFERROR(B{r}/B{r-1}-1,0)").number_format = "0.0%;-0.0%;-"
    for j in range(1, 10): ws.cell(r, j).border = BOX; ws.cell(r, j).font = BASE
tr = 8 + len(months)
ws.cell(tr, 1, "Total H1").font = Font(name=F, bold=True)
for j, L in enumerate("BCDE", 2):
    ws.cell(tr, j, f"=SUM({L}8:{L}{tr-1})").number_format = "#,##0"
ws.cell(tr, 6, f"=IFERROR(E{tr}/C{tr},0)").number_format = "0.0%"
ws.cell(tr, 7, f"=IFERROR(D{tr}/B{tr},0)").number_format = "0.00%"
ws.cell(tr, 8, f'=IFERROR(SUMIFS({rng("H")},{rng("C")},{qcrit})/C{tr},0)').number_format = "0"
for j in range(1, 10):
    c = ws.cell(tr, j); c.border = BOX; c.font = Font(name=F, bold=True); c.fill = PatternFill("solid", fgColor="DDEBF7")

green, red = PatternFill("solid", fgColor="C6EFCE"), PatternFill("solid", fgColor="FFC7CE")
ws.conditional_formatting.add(f"F8:F{tr}", CellIsRule(operator="greaterThanOrEqual", formula=["$B$4"], fill=green))
ws.conditional_formatting.add(f"F8:F{tr}", CellIsRule(operator="lessThan", formula=["$B$4"], fill=red))
ws.conditional_formatting.add(f"G8:G{tr}", CellIsRule(operator="greaterThan", formula=["$B$5"], fill=red))
ws.conditional_formatting.add(f"G8:G{tr}", CellIsRule(operator="lessThanOrEqual", formula=["$B$5"], fill=green))
for c, w in zip("ABCDEFGHI", [12, 11, 11, 11, 15, 13, 13, 10, 14]): ws.column_dimensions[c].width = w

# Queue comparison block (always all queues)
qr = tr + 3
ws.cell(qr - 1, 1, "Queue comparison (H1 2026)").font = Font(name=F, bold=True, size=12)
header(ws, qr, ["Queue", "Offered", "Service Level", "Abandon Rate", "AHT (sec)"])
for k, q in enumerate(["Billing", "Tech Support", "Sales"]):
    r = qr + 1 + k
    ws.cell(r, 1, q).font = BASE
    ws.cell(r, 2, f'=SUMIFS({rng("D")},{rng("C")},A{r})').number_format = "#,##0"
    ws.cell(r, 3, f'=SUMIFS({rng("G")},{rng("C")},A{r})/SUMIFS({rng("E")},{rng("C")},A{r})').number_format = "0.0%"
    ws.cell(r, 4, f'=SUMIFS({rng("F")},{rng("C")},A{r})/B{r}').number_format = "0.00%"
    ws.cell(r, 5, f'=SUMIFS({rng("H")},{rng("C")},A{r})/SUMIFS({rng("E")},{rng("C")},A{r})').number_format = "0"
    for j in range(1, 6): ws.cell(r, j).border = BOX
ws.conditional_formatting.add(f"C{qr+1}:C{qr+3}", ColorScaleRule(start_type="min", start_color="F8696B",
                              end_type="max", end_color="63BE7B"))

ch = LineChart(); ch.title = "Calls offered by month"; ch.y_axis.title = "Calls"; ch.height, ch.width = 7.5, 15
ch.add_data(Reference(ws, min_col=2, min_row=7, max_row=tr - 1), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=1, min_row=8, max_row=tr - 1))
bc = BarChart(); bc.title = "Service level by month"; bc.y_axis.title = "Service level"; bc.height, bc.width = 7.5, 15
bc.add_data(Reference(ws, min_col=6, min_row=7, max_row=tr - 1), titles_from_data=True)
bc.set_categories(Reference(ws, min_col=1, min_row=8, max_row=tr - 1)); bc.y_axis.numFmt = "0%"
bc.y_axis.scaling.min = 0.5; bc.y_axis.scaling.max = 1.0
for c in (ch, bc):
    c.roundedCorners = False; c.legend = None
    c.x_axis.delete = False; c.y_axis.delete = False
    c.title.overlay = False; c.y_axis.title.overlay = False
ws.add_chart(ch, "K3"); ws.add_chart(bc, "K19")

# ---------------- Erlang C ----------------
ws = wb.create_sheet("Erlang C")
ws["A1"] = "Erlang C Staffing Calculator"; ws["A1"].font = Font(name=F, bold=True, size=14)
inputs = [("Calls in interval", 120, "#,##0", "Example: a peak 30-minute interval"),
          ("Average handle time (sec)", 420, "#,##0", "Talk + hold + after-call work"),
          ("Interval length (sec)", 1800, "#,##0", "1800 = 30 minutes"),
          ("Service level target", 0.80, "0%", "Share of calls answered within the threshold"),
          ("Answer threshold (sec)", 30, "#,##0", "The '30' in 80/30"),
          ("Shrinkage", 0.30, "0%", "Breaks, meetings, training, PTO - assumption")]
header(ws, 3, ["Input", "Value", "Note"])
for i, (lab, val, fmt, note) in enumerate(inputs, 4):
    ws.cell(i, 1, lab).font = BASE
    c = ws.cell(i, 2, val); c.font, c.fill, c.number_format, c.border = INPUT, YELLOW, fmt, BOX
    ws.cell(i, 3, note).font = Font(name=F, italic=True, color="808080")

header(ws, 11, ["Output", "Value"])
outs = [("Traffic intensity (Erlangs)", "=B4*B5/B6", "0.00"),
        ("Agents on phones required", f'=IFERROR(INDEX(A17:A66,MATCH(1,INDEX((D17:D66>=B7)*1,0),0)),"> range")', "0"),
        ("Scheduled agents (with shrinkage)", "=IFERROR(ROUNDUP(B13/(1-B9),0),\"-\")", "0"),
        ("Occupancy at required agents", "=IFERROR(B12/B13,\"-\")", "0.0%")]
for i, (lab, f, fmt) in enumerate(outs, 12):
    ws.cell(i, 1, lab).font = Font(name=F, bold=True)
    c = ws.cell(i, 2, f); c.number_format, c.border = fmt, BOX; c.font = Font(name=F, bold=True)

header(ws, 16, ["Agents (N)", "Prob. of waiting (Erlang C)", "ASA (sec)", "Service level", "Occupancy"])
for k in range(50):
    r = 17 + k
    ws.cell(r, 1, f"=MAX(1,ROUNDUP($B$12,0))+{k}").number_format = "0"
    # Erlang C via Poisson: P(N,A) / (P(N,A) + (1 - A/N) * CDF(N-1,A))
    ws.cell(r, 2, f"=IF(A{r}<=$B$12,1,POISSON(A{r},$B$12,FALSE)/(POISSON(A{r},$B$12,FALSE)+(1-$B$12/A{r})*POISSON(A{r}-1,$B$12,TRUE)))").number_format = "0.0%"
    ws.cell(r, 3, f'=IF(A{r}<=$B$12,"-",B{r}*$B$5/(A{r}-$B$12))').number_format = "0.0"
    ws.cell(r, 4, f"=IF(A{r}<=$B$12,0,1-B{r}*EXP(-(A{r}-$B$12)*$B$8/$B$5))").number_format = "0.0%"
    ws.cell(r, 5, f"=$B$12/A{r}").number_format = "0.0%"
    for j in range(1, 6): ws.cell(r, j).font = BASE
ws.conditional_formatting.add("D17:D66", CellIsRule(operator="greaterThanOrEqual", formula=["$B$7"], fill=green))
ws["G16"] = "Method"; ws["G16"].font = Font(name=F, bold=True)
ws["G17"] = "Erlang C probability uses POISSON(): EC = P(N) / (P(N) + (1 - A/N) * CDF(N-1))."
ws["G18"] = "Service level = 1 - EC * EXP(-(N - A) * threshold / AHT). Required = first N meeting target."
for c in ("G17", "G18"): ws[c].font = Font(name=F, italic=True, color="595959")
for c, w in zip("ABCDE", [34, 24, 12, 14, 12]): ws.column_dimensions[c].width = w
ws.column_dimensions["C"].width = 44

out = ROOT / "excel" / "contact_center_kpi_workbook.xlsx"
wb.save(out); print("saved", out)
