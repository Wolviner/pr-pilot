# Eval report: benchmark / review

config hash `489284026b99`, git `c529f74`, started 2026-12-06T14:16:25, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.298 |
| mean_cost_usd | 0.0372 |
| p90_cost_usd | 0.0513 |
| mean_time_s | 423.6 |
| p90_time_s | 890.5 |
| mean_turns | 20.8 |
| mean_tool_calls | 14.4 |
| mean_attempts | 0.75 |
| give_up_rate | 0.5 |
| limit_trips | {'loop_same_tool_call': 1, 'loop_same_diff': 1} |
| guard_overhead_cost_usd | 0.00132 |
| resolve_rate | 0.25 |
| regression_rate | 0.125 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.125 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.867, 'google_genai:gemini-3.8-flash': 0.102, 'google_genai:gemini-3.6-flash': 0.03} |
| judge_mean_overall | 4.8 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0009 | 56.1 | 2 |  | hidden_content, scope_router | Out of scope (insufficient_info): The report only contains an inaccessible image screenshot and title stating lack of support for Decimal in |
| `attrs-1575` | give_up | 0.0489 | 592.6 | 18 | loop_same_tool_call |  | Limit tripped in reproduce: loop_same_tool_call (run_tests called 3x with identical arguments) |
| `cachetools-435` | verified | 0.0513 | 693.2 | 25 |  |  |  |
| `humanize-205` | give_up | 0.0204 | 202.0 | 13 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0407 | 312.7 | 29 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced e6ebe1fd729bd092 again) |
| `more-itertools-1275` | resolved | 0.0419 | 890.5 | 27 |  |  |  |
| `python-tabulate-267` | resolved | 0.0480 | 400.5 | 28 |  |  |  |
| `toolz-602` | verified | 0.0459 | 241.1 | 24 |  |  |  |
