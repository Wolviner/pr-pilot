# Eval report: benchmark / baseline

config hash `70ea51d90b69`, git `0a4a046`, started 2026-12-03T15:36:39, budget $0.75

| Metric | Value |
|---|---|
| tasks | 3 |
| ran | 3 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.0793 |
| mean_cost_usd | 0.0264 |
| p90_cost_usd | 0.0455 |
| mean_time_s | 286.4 |
| p90_time_s | 412.7 |
| mean_turns | 18.7 |
| mean_tool_calls | 13.0 |
| mean_attempts | 1.0 |
| give_up_rate | 0.333 |
| limit_trips | {} |
| guard_overhead_cost_usd | 0.00089 |
| resolve_rate | 0.0 |
| regression_rate | 0.667 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.0 |
| judge_mean_overall | 5.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `cachetools-435` | verified | 0.0234 | 324.7 | 19 |  |  |  |
| `humanize-333` | verified | 0.0455 | 412.7 | 28 |  | diff_policy |  |
| `marshmallow-2891` | give_up | 0.0103 | 121.8 | 9 |  |  | plan_fix failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand. Spik |
