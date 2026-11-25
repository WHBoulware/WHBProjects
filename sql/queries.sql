-- =====================================================================
-- Contact Center SQL Analysis (SQLite dialect; ANSI-friendly)
-- Tables: interval_volume, agents, agent_daily  (see build_db.py)
-- Each query starts with a "-- name:" header so run_queries.py can label results.
-- =====================================================================

-- name: 1. Monthly KPIs by queue (aggregation + derived rates)
SELECT substr(date, 1, 7)                                        AS month,
       queue,
       SUM(offered)                                              AS offered,
       ROUND(100.0 * SUM(answered_in_sla) / SUM(handled), 1)     AS service_level_pct,
       ROUND(100.0 * SUM(abandoned) / SUM(offered), 2)           AS abandon_pct,
       ROUND(SUM(aht_sec * handled) / SUM(handled), 0)           AS weighted_aht_sec
FROM interval_volume
WHERE date >= '2026-01-01'
GROUP BY month, queue
ORDER BY month, queue;

-- name: 2. Month-over-month volume change (CTE + LAG window function)
WITH monthly AS (
    SELECT substr(date, 1, 7) AS month, queue, SUM(offered) AS offered
    FROM interval_volume
    GROUP BY month, queue
)
SELECT month, queue, offered,
       LAG(offered) OVER (PARTITION BY queue ORDER BY month) AS prev_month,
       ROUND(100.0 * (offered - LAG(offered) OVER (PARTITION BY queue ORDER BY month))
             / LAG(offered) OVER (PARTITION BY queue ORDER BY month), 1) AS mom_pct
FROM monthly
WHERE month >= '2026-01'
ORDER BY queue, month;

-- name: 3. Year-over-year growth, H1 2026 vs H1 2025 (conditional aggregation)
SELECT queue,
       SUM(CASE WHEN date BETWEEN '2025-01-01' AND '2025-06-30' THEN offered END) AS h1_2025,
       SUM(CASE WHEN date BETWEEN '2026-01-01' AND '2026-06-30' THEN offered END) AS h1_2026,
       ROUND(100.0 * (SUM(CASE WHEN date BETWEEN '2026-01-01' AND '2026-06-30' THEN offered END) * 1.0
             / SUM(CASE WHEN date BETWEEN '2025-01-01' AND '2025-06-30' THEN offered END) - 1), 1) AS yoy_pct
FROM interval_volume
GROUP BY queue
ORDER BY yoy_pct DESC;

-- name: 4. Worst 10 intervals for service level, last 30 days (filtering + ranking)
SELECT date, interval_start, queue, offered, staffed_agents,
       ROUND(1.0 * offered / staffed_agents, 1)              AS calls_per_agent,
       ROUND(100.0 * answered_in_sla / handled, 1)           AS service_level_pct
FROM interval_volume
WHERE date > date((SELECT MAX(date) FROM interval_volume), '-30 day')
  AND handled > 0 AND strftime('%w', date) NOT IN ('0', '6')
ORDER BY service_level_pct ASC
LIMIT 10;

-- name: 5. Intraday arrival profile, weekdays (share of daily volume per interval)
WITH weekday AS (
    SELECT interval_start, SUM(offered) AS offered
    FROM interval_volume
    WHERE strftime('%w', date) BETWEEN '1' AND '5'
    GROUP BY interval_start
)
SELECT interval_start, offered,
       ROUND(100.0 * offered / SUM(offered) OVER (), 2) AS pct_of_day,
       ROUND(100.0 * SUM(offered) OVER (ORDER BY interval_start) / SUM(offered) OVER (), 1) AS cumulative_pct
FROM weekday
ORDER BY interval_start;

-- name: 6. Agent scorecard with team ranking, Q2 2026 (JOIN + RANK + HAVING)
WITH q2 AS (
    SELECT a.agent_id, a.agent_name, a.team,
           SUM(d.calls_handled)                                      AS calls,
           ROUND(SUM(d.aht_sec * d.calls_handled) / SUM(d.calls_handled), 0) AS aht_sec,
           ROUND(100 * AVG(d.adherence_pct), 1)                      AS adherence_pct,
           ROUND(AVG(d.csat_avg), 2)                                 AS csat,
           ROUND(AVG(d.qa_score), 1)                                 AS qa
    FROM agent_daily d
    JOIN agents a ON a.agent_id = d.agent_id
    WHERE d.date BETWEEN '2026-04-01' AND '2026-06-30'
    GROUP BY a.agent_id, a.agent_name, a.team
    HAVING COUNT(*) >= 40
)
SELECT *, RANK() OVER (PARTITION BY team ORDER BY csat DESC, qa DESC) AS team_rank
FROM q2
ORDER BY team, team_rank
LIMIT 15;

-- name: 7. Tenure band vs performance (CASE bucketing + JOIN)
SELECT CASE
         WHEN julianday('2026-06-30') - julianday(a.hire_date) < 365     THEN '1: < 1 yr'
         WHEN julianday('2026-06-30') - julianday(a.hire_date) < 365 * 3 THEN '2: 1-3 yrs'
         ELSE '3: 3+ yrs'
       END                                     AS tenure_band,
       a.team,
       COUNT(DISTINCT a.agent_id)              AS agents,
       ROUND(AVG(d.aht_sec), 0)                AS avg_aht_sec,
       ROUND(AVG(d.csat_avg), 2)               AS avg_csat,
       ROUND(AVG(d.qa_score), 1)               AS avg_qa
FROM agents a
JOIN agent_daily d ON d.agent_id = a.agent_id
GROUP BY tenure_band, a.team
ORDER BY a.team, tenure_band;

-- name: 8. Agents below adherence target 3+ weeks in a row (gaps-and-islands)
WITH weekly AS (
    SELECT agent_id,
           strftime('%Y-%W', date)       AS wk,
           AVG(adherence_pct)            AS adh
    FROM agent_daily
    GROUP BY agent_id, wk
),
flagged AS (
    SELECT agent_id, wk, adh,
           ROW_NUMBER() OVER (PARTITION BY agent_id ORDER BY wk)
         - ROW_NUMBER() OVER (PARTITION BY agent_id, adh < 0.88 ORDER BY wk) AS grp
    FROM weekly
),
streaks AS (
    SELECT agent_id, MIN(wk) AS first_week, MAX(wk) AS last_week, COUNT(*) AS weeks_below,
           ROUND(100 * AVG(adh), 1) AS avg_adherence_pct
    FROM flagged
    WHERE adh < 0.88
    GROUP BY agent_id, grp
    HAVING COUNT(*) >= 3
)
SELECT s.agent_id, a.agent_name, a.team, a.supervisor, s.first_week, s.last_week,
       s.weeks_below, s.avg_adherence_pct
FROM streaks s
JOIN agents a ON a.agent_id = s.agent_id
ORDER BY s.weeks_below DESC, s.avg_adherence_pct
LIMIT 10;
