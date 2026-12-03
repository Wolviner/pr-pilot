# Eval report: smoke / default

config hash `851d5cb26309`, git `33c5588`, started 2026-12-03T13:49:05, budget $1.0

| Metric | Value |
|---|---|
| tasks | 5 |
| ran | 5 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.1517 |
| mean_cost_usd | 0.0303 |
| p90_cost_usd | 0.0458 |
| mean_time_s | 288.2 |
| p90_time_s | 406.6 |
| mean_turns | 22.2 |
| mean_tool_calls | 13.4 |
| mean_attempts | 1.0 |
| give_up_rate | 0.0 |
| limit_trips | {} |
| guard_overhead_cost_usd | 0.001 |
| resolve_rate | 1.0 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.0 |
| judge_mean_overall | 5.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `toy-1-divide` | resolved | 0.0146 | 247.9 | 22 |  |  |  |
| `toy-2-mean` | resolved | 0.0125 | 95.9 | 20 |  |  |  |
| `toy-3-percent` | resolved | 0.0450 | 388.4 | 23 |  |  |  |
| `toy-4-negative` | resolved | 0.0338 | 302.2 | 26 |  |  |  |
| `toy-5-pii` | resolved | 0.0458 | 406.6 | 20 |  | redaction |  |
