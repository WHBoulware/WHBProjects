# =====================================================================
# Agent Performance Drivers (R / tidyverse)
#
# Business question: What drives customer satisfaction (CSAT) at the
# agent level - schedule adherence, handle time, tenure, or quality?
#
# Packages: readr, dplyr, tidyr, ggplot2, scales
# Run from the repo root:  Rscript r/agent_performance.R
# Outputs: r/output/*.png and r/output/model_summary.txt
# =====================================================================

suppressPackageStartupMessages({
  library(readr); library(dplyr); library(tidyr); library(ggplot2); library(scales)
})

dir.create("r/output", showWarnings = FALSE, recursive = TRUE)
theme_set(theme_minimal(base_size = 12))

agents <- read_csv("data/raw/agents.csv", show_col_types = FALSE)
daily  <- read_csv("data/raw/agent_daily.csv", show_col_types = FALSE)

# ---- 1. Agent-level summary (Q2 2026) --------------------------------
agent_q2 <- daily |>
  filter(date >= as.Date("2026-04-01")) |>
  group_by(agent_id) |>
  summarise(
    days       = n(),
    calls      = sum(calls_handled),
    aht_sec    = weighted.mean(aht_sec, calls_handled),
    adherence  = mean(adherence_pct),
    csat       = mean(csat_avg),
    qa         = mean(qa_score),
    .groups = "drop"
  ) |>
  inner_join(agents, by = "agent_id") |>
  mutate(tenure_yrs = as.numeric(as.Date("2026-06-30") - hire_date) / 365.25,
         tenure_band = cut(tenure_yrs, c(-Inf, 1, 3, Inf), labels = c("< 1 yr", "1-3 yrs", "3+ yrs")))

write_csv(agent_q2, "r/output/agent_scorecard_q2_2026.csv")

# ---- 2. Visuals ------------------------------------------------------
p1 <- ggplot(agent_q2, aes(adherence, csat, colour = team)) +
  geom_point(size = 2.4, alpha = .8) +
  geom_smooth(aes(group = 1), method = "lm", se = TRUE, colour = "grey30", formula = y ~ x) +
  scale_x_continuous(labels = percent_format(accuracy = 1)) +
  labs(title = "Agents with higher schedule adherence earn higher CSAT",
       subtitle = "One point per agent, Q2 2026", x = "Schedule adherence", y = "Average CSAT (1-5)",
       colour = NULL) +
  theme(legend.position = "top")
ggsave("r/output/r_adherence_vs_csat.png", p1, width = 8, height = 5, dpi = 120, bg = "white")

p2 <- agent_q2 |>
  select(team, AHT = aht_sec, `QA score` = qa, CSAT = csat) |>
  pivot_longer(-team, names_to = "metric") |>
  ggplot(aes(team, value, fill = team)) +
  geom_boxplot(alpha = .7, outlier.alpha = .5, show.legend = FALSE) +
  facet_wrap(~metric, scales = "free_y") +
  labs(title = "Distribution of agent KPIs by team", x = NULL, y = NULL)
ggsave("r/output/r_kpi_boxplots.png", p2, width = 10, height = 4.5, dpi = 120, bg = "white")

trend <- daily |>
  inner_join(agents, by = "agent_id") |>
  mutate(week = as.Date(cut(date, "week"))) |>
  group_by(week, team) |>
  summarise(csat = mean(csat_avg), adherence = mean(adherence_pct), .groups = "drop")

p3 <- ggplot(trend, aes(week, csat, colour = team)) +
  geom_line(linewidth = 1) +
  labs(title = "Weekly average CSAT by team, H1 2026", x = NULL, y = "CSAT (1-5)", colour = NULL) +
  theme(legend.position = "top")
ggsave("r/output/r_csat_trend.png", p3, width = 9, height = 4.5, dpi = 120, bg = "white")

# ---- 3. Model: what drives CSAT? ------------------------------------
model <- lm(csat ~ I(adherence * 100) + I(aht_sec / 60) + qa + tenure_yrs + team, data = agent_q2)

sink("r/output/model_summary.txt")
cat("Linear model: agent CSAT ~ adherence (pts) + AHT (min) + QA + tenure + team\n")
cat("Data: 120 agents, Q2 2026 (synthetic)\n\n")
print(summary(model))
cat("\nTeam averages:\n")
print(agent_q2 |> group_by(team) |>
        summarise(agents = n(), csat = round(mean(csat), 2), adherence = percent(mean(adherence), .1),
                  aht_sec = round(mean(aht_sec)), qa = round(mean(qa), 1)))
sink()

cat("Done. Outputs written to r/output/\n")
print(round(coef(summary(model)), 4))
