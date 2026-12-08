# Eval report: benchmark / lite

config hash `3d5f7b767234`, git `16b3e8c`, started 2026-12-08T18:30:28, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 1 |
| errors | 6 |
| skipped_budget | 1 |
| total_cost_usd | 0.0103 |
| mean_cost_usd | 0.0103 |
| p90_cost_usd | 0.0103 |
| mean_time_s | 96.2 |
| p90_time_s | 96.2 |
| mean_turns | 0.0 |
| mean_tool_calls | 0.0 |
| mean_attempts | 0.0 |
| give_up_rate | 1.0 |
| limit_trips | {} |
| guard_overhead_cost_usd | 0.01033 |
| resolve_rate | 0.0 |
| regression_rate | 0.0 |
| localization_hit_rate | None |
| false_block_rate | 0.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0103 | 96.2 | 0 |  |  | input_guard failed: TimeoutError:  |
| `attrs-1575` | give_up | 0.0002 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `cachetools-435` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently exper |
| `humanize-205` | give_up | 0.0003 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `marshmallow-2870` | give_up | 0.0002 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `more-itertools-1275` | give_up | 0.0086 |  | 8 |  |  | provider_unavailable: localize failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experien |
| `python-tabulate-267` | give_up | 0.0001 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `toolz-602` | skipped (quota) | | | | | | |
