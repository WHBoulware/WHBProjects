# IEX ↔ Amazon Connect roster audit

- IEX agents: **120** · Connect users: **120** · issues found: **9**
- Contacts handled this week by agents IEX can't match: **468**

| severity   | issue                             |   iex_agent_id | agent_name   | acd_logon   | detail                                                                  |
|:-----------|:----------------------------------|---------------:|:-------------|:------------|:------------------------------------------------------------------------|
| High       | Blank ACD logon in IEX            |          41061 | Finn Hart    |             | No states or contacts can be attributed                                 |
| High       | Connect user missing from IEX     |                | Eli Hayes    | ehayes1111  | Handled 157 contacts this week that IEX cannot credit                   |
| High       | Connect user missing from IEX     |                | Finn Hart    | fhart1061   | Handled 147 contacts this week that IEX cannot credit                   |
| High       | Connect user missing from IEX     |                | Mira Grant   | mgrant1009  | Handled 164 contacts this week that IEX cannot credit                   |
| High       | Duplicate ACD logon in IEX        |          41009 | Mira Grant   | mshah1010   | Shared by IEX IDs 41009, 41010; one agent's states are credited to both |
| High       | Duplicate ACD logon in IEX        |          41010 | Maya Shah    | mshah1010   | Shared by IEX IDs 41009, 41010; one agent's states are credited to both |
| High       | IEX logon not found in Connect    |          49999 | Former Agent | fagent0999  | Termed or renamed in Connect; deactivate in IEX or fix the logon        |
| High       | Logon case mismatch               |          41004 | Owen Patel   | OPATEL1004  | Connect username is 'opatel1004'                                        |
| Medium     | MU does not match Connect routing |          41076 | Nico Bell    | nbell1076   | IEX MU 10 - Billing vs Connect hierarchy Tech Support                   |
