"""
Roster audit: NICE IEX agent roster vs. Amazon Connect users and CTR activity.

If an agent's ACD logon in IEX doesn't match their Connect username exactly, IEX can't attribute that
agent's states or handled contacts: adherence is wrong, the agent looks absent, and forecast history and
agent-level productivity under-count. This audit catches the common causes before they reach RTA or
payroll-adjacent reporting.

Run from repo root:  python integrations/roster_audit.py   ->  integrations/output/roster_audit.md / .csv
"""
from pathlib import Path
import gzip, json
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "integrations" / "output"; OUT.mkdir(parents=True, exist_ok=True)

iex = pd.read_csv(ROOT / "nice-iex/data/iex_agent_roster.csv")
cx = pd.read_csv(ROOT / "amazon-connect/data/connect_users.csv")
ctmap = pd.read_csv(ROOT / "integrations/config/queue_ct_map.csv")
mu_for_team = dict(zip(ctmap.connect_queue_name, ctmap.wfm_mu))

# Agents who actually handled contacts this week, from CTRs
handled = {}
for f in sorted((ROOT / "amazon-connect/data/ctr").glob("*.jsonl.gz")):
    with gzip.open(f, "rt") as fh:
        for rec in map(json.loads, fh):
            u = (rec.get("Agent") or {}).get("Username")
            if u:
                handled[u] = handled.get(u, 0) + 1

cx_users = set(cx.Username)
cx_lower = {u.lower(): u for u in cx_users}
issues = []
def add(sev, issue, iex_id, name, logon, detail):
    issues.append({"severity": sev, "issue": issue, "iex_agent_id": iex_id, "agent_name": name,
                   "acd_logon": logon, "detail": detail})

dups = iex[iex.acd_logon.notna() & iex.acd_logon.duplicated(keep=False)]
for r in iex.itertuples():
    if pd.isna(r.acd_logon):
        add("High", "Blank ACD logon in IEX", r.iex_agent_id, r.agent_name, "", "No states or contacts can be attributed")
    elif r.acd_logon in cx_users:
        team = cx.set_index("Username").loc[r.acd_logon, "HierarchyLevel2"]
        if mu_for_team.get(team) != r.mu:
            add("Medium", "MU does not match Connect routing", r.iex_agent_id, r.agent_name, r.acd_logon,
                f"IEX {r.mu} vs Connect hierarchy {team}")
    elif r.acd_logon.lower() in cx_lower:
        add("High", "Logon case mismatch", r.iex_agent_id, r.agent_name, r.acd_logon,
            f"Connect username is '{cx_lower[r.acd_logon.lower()]}'")
    else:
        add("High", "IEX logon not found in Connect", r.iex_agent_id, r.agent_name, r.acd_logon,
            "Termed or renamed in Connect; deactivate in IEX or fix the logon")
for logon, g in dups.groupby("acd_logon"):
    for r in g.itertuples():
        add("High", "Duplicate ACD logon in IEX", r.iex_agent_id, r.agent_name, logon,
            f"Shared by IEX IDs {', '.join(map(str, g.iex_agent_id))}; one agent's states are credited to both")
mapped = set(iex.acd_logon.dropna().str.lower())
for u in sorted(cx_users):
    if u.lower() not in mapped:
        add("High", "Connect user missing from IEX", "", f"{cx.set_index('Username').loc[u, 'FirstName']} "
            f"{cx.set_index('Username').loc[u, 'LastName']}", u,
            f"Handled {handled.get(u, 0)} contacts this week that IEX cannot credit")

audit = pd.DataFrame(issues).sort_values(["severity", "issue"])
audit.to_csv(OUT / "roster_audit.csv", index=False)
unattributed = sum(handled.get(u, 0) for u in cx_users if u.lower() not in mapped)
md = ["# IEX ↔ Amazon Connect roster audit\n",
      f"- IEX agents: **{len(iex)}** · Connect users: **{len(cx)}** · issues found: **{len(audit)}**",
      f"- Contacts handled this week by agents IEX can't match: **{unattributed}**\n",
      audit.to_markdown(index=False)]
(OUT / "roster_audit.md").write_text("\n".join(md) + "\n")
print("\n".join(md))
