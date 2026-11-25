"""Builds docs/index.html: an interactive Plotly dashboard published with GitHub Pages.
Run from repo root: python dashboard/build_dashboard.py
"""
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

ROOT = Path(__file__).resolve().parents[1]
d = pd.read_csv(ROOT / "data/processed/daily_queue_kpis.csv", parse_dates=["date"])
iv = pd.read_csv(ROOT / "data/raw/interval_volume.csv", parse_dates=["date"])
ad = pd.read_csv(ROOT / "data/raw/agent_daily.csv", parse_dates=["date"]).merge(
    pd.read_csv(ROOT / "data/raw/agents.csv"), on="agent_id")
QUEUES = ["Billing", "Tech Support", "Sales"]
COLORS = dict(zip(QUEUES, ["#2563eb", "#f59e0b", "#10b981"]))
LAYOUT = dict(template="plotly_white", font=dict(family="Inter, Arial", size=12),
              margin=dict(l=55, r=20, t=95, b=45), legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, title_text=""),
              title_y=0.96, title_x=0.01)

h1 = d[d.date >= "2026-01-01"]
def kpis(df):
    s = df.sum(numeric_only=True)
    return {"Calls offered": f"{s.offered:,.0f}", "Service level (80/30)": f"{s.answered_in_sla / s.handled:.1%}",
            "Abandon rate": f"{s.abandoned / s.offered:.2%}", "Avg handle time": f"{s.handle_sec / s.handled / 60:.1f} min",
            "Occupancy": f"{s.handle_sec / (s.agent_intervals * 1800):.0%}"}
tiles = kpis(h1)

# 1. Weekly volume with range slider
wk = d.set_index("date").groupby("queue").resample("W-SUN", label="right")[["offered", "handled", "answered_in_sla"]].sum().reset_index()
wk = wk[(wk.date > d.date.min() + pd.Timedelta(days=6)) & (wk.date <= d.date.max())]  # complete weeks only
wk["sl"] = wk.answered_in_sla / wk.handled
f1 = go.Figure()
for q in QUEUES:
    w = wk[wk.queue == q]
    f1.add_scatter(x=w.date, y=w.offered, name=q, line=dict(color=COLORS[q], width=2.5),
                   customdata=w.sl, hovertemplate="%{x|%b %d, %Y}<br>%{y:,} calls<br>SL %{customdata:.1%}<extra>" + q + "</extra>")
f1.update_layout(title="Weekly calls offered", xaxis=dict(rangeslider=dict(visible=True), type="date"), height=420, **LAYOUT)

# 2. Monthly service level vs target with queue buttons
m = d.assign(month=d.date.dt.to_period("M").dt.to_timestamp()).groupby(["month", "queue"]).sum(numeric_only=True).reset_index()
m["sl"] = m.answered_in_sla / m.handled
f2 = go.Figure()
for q in QUEUES:
    mm = m[m.queue == q]
    f2.add_bar(x=mm.month, y=mm.sl, name=q, marker_color=COLORS[q], hovertemplate="%{x|%b %Y}: %{y:.1%}<extra>" + q + "</extra>")
f2.add_hline(y=0.8, line_dash="dash", line_color="#6b7280", annotation_text="80% target")
buttons = [dict(label="All", method="update", args=[{"visible": [True] * 3}])] + [
    dict(label=q, method="update", args=[{"visible": [q == x for x in QUEUES]}]) for q in QUEUES]
f2.update_layout(title="Monthly service level by queue", barmode="group", yaxis=dict(tickformat=".0%", range=[0.6, 1]),
                 updatemenus=[dict(buttons=buttons, direction="down", x=1, xanchor="right", y=1.25)], height=420, **LAYOUT)

# 3. Intraday heatmap (weekday x interval)
iv["dow"] = iv.date.dt.dayofweek
hm = iv.groupby(["interval_start", "dow"]).offered.mean().unstack()
f3 = go.Figure(go.Heatmap(z=hm.values, x=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], y=hm.index,
               colorscale="Blues", hovertemplate="%{x} %{y}<br>%{z:.1f} avg calls per queue<extra></extra>",
               colorbar=dict(title="Calls")))
f3.update_layout(title="Arrival pattern (avg calls per interval per queue)", yaxis=dict(autorange="reversed"), height=560, **LAYOUT)

# 4. Agent adherence vs CSAT (Q2 2026)
a = (ad[ad.date >= "2026-04-01"].groupby(["agent_id", "agent_name", "team"])
     .agg(adherence=("adherence_pct", "mean"), csat=("csat_avg", "mean"), qa=("qa_score", "mean"),
          calls=("calls_handled", "sum")).reset_index())
f4 = px.scatter(a, x="adherence", y="csat", color="team", size="calls", color_discrete_map=COLORS,
                hover_name="agent_name", hover_data={"qa": ":.1f", "calls": ":,", "adherence": ":.1%", "csat": ":.2f"},
                trendline="ols", trendline_scope="overall", trendline_color_override="#374151")
f4.update_layout(title="Agent schedule adherence vs CSAT, Q2 2026", xaxis_tickformat=".0%",
                 xaxis_title="Schedule adherence", yaxis_title="Average CSAT (1-5)", height=480, **LAYOUT)

figs = [f.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False, "responsive": True})
        for f in (f1, f2, f3, f4)]
tile_html = "".join(f'<div class="tile"><div class="v">{v}</div><div class="k">{k}</div></div>' for k, v in tiles.items())
html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Contact Center Operations Dashboard | Data Analyst Portfolio</title>
<script src="plotly.min.js"></script>
<style>
 body{{font-family:Inter,Arial,sans-serif;margin:0;background:#f3f4f6;color:#111827}}
 header{{background:#1e3a5f;color:#fff;padding:28px 32px}} header h1{{margin:0 0 6px;font-size:26px}}
 header p{{margin:0;opacity:.85}} header a{{color:#93c5fd}}
 main{{max-width:1200px;margin:0 auto;padding:24px}}
 .tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-bottom:20px}}
 .tile{{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
 .tile .v{{font-size:28px;font-weight:700;color:#1e3a5f}} .tile .k{{color:#6b7280;font-size:13px;margin-top:4px}}
 .card{{background:#fff;border-radius:10px;padding:10px;margin-bottom:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
 .grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px}} @media(max-width:900px){{.grid{{grid-template-columns:1fr}}}}
 footer{{text-align:center;color:#6b7280;font-size:13px;padding:10px 0 30px}}
</style></head><body>
<header><h1>Contact Center Operations Dashboard</h1>
<p>Interactive Plotly dashboard · KPI tiles show H1 2026 · synthetic data ·
<a href="https://github.com/WHBoulware/WHBProjects">View the full portfolio on GitHub</a></p></header>
<main><div class="tiles">{tile_html}</div>
<div class="card">{figs[0]}</div>
<div class="grid"><div class="card">{figs[1]}</div><div class="card">{figs[3]}</div></div>
<div class="card">{figs[2]}</div>
<footer>Built with Python + Plotly · source: dashboard/build_dashboard.py</footer></main></body></html>"""
out = ROOT / "docs" / "index.html"
out.parent.mkdir(exist_ok=True)
out.write_text(html)
from plotly.offline import get_plotlyjs
(out.parent / "plotly.min.js").write_text(get_plotlyjs())
print("wrote", out, f"{out.stat().st_size/1e6:.1f} MB")
