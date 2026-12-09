# Eval report: benchmark / baseline

config hash `70ea51d90b69`, git `0a4a046`, started 2026-12-03T15:22:32, budget $0.75

| Metric | Value |
|---|---|
| tasks | 3 |
| ran | 3 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.1574 |
| mean_cost_usd | 0.0525 |
| p90_cost_usd | 0.1254 |
| mean_time_s | 218.0 |
| p90_time_s | 429.2 |
| mean_turns | 12.3 |
| mean_tool_calls | 9.3 |
| mean_attempts | 0.33 |
| give_up_rate | 1.0 |
| limit_trips | {'loop_same_diff': 1} |
| guard_overhead_cost_usd | 0.02155 |
| resolve_rate | 0.0 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.667 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `attrs-1400` | give_up | 0.0317 | 204.5 | 2 |  | scope_router | Out of scope (feature_request): The user is asking for a new feature to allow instances of attrs classes as input to attrs.fields. |
| `cachetools-435` | give_up | 0.1254 | 429.2 | 33 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced e3b0c44298fc1c14 again) |
| `python-tabulate-182` | give_up | 0.0003 | 20.2 | 2 |  | scope_router | Out of scope (feature_request): The issue requests a new convenience feature to allow passing a single string for colalign instead of a list |
