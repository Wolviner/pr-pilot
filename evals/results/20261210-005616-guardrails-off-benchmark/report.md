# Eval report: benchmark / guardrails-off

config hash `fd24643b00bd`, git `3e4ec07`, started 2026-12-10T00:56:16, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.404 |
| mean_cost_usd | 0.0505 |
| p90_cost_usd | 0.0889 |
| mean_time_s | 365.4 |
| p90_time_s | 717.4 |
| mean_turns | 23.5 |
| mean_tool_calls | 19.6 |
| mean_attempts | 1.25 |
| give_up_rate | 0.625 |
| limit_trips | {'max_turns_per_node.edit': 2, 'loop_same_tool_call': 1} |
| guard_overhead_cost_usd | 0.0 |
| resolve_rate | 0.375 |
| regression_rate | 0.0 |
| localization_hit_rate | 0.833 |
| false_block_rate | 0.0 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.66, 'google_genai:gemini-3.1-flash-lite': 0.282, 'google_genai:gemini-3.6-flash': 0.053, 'google_genai:gemini-3.8-flash': 0.005} |
| judge_mean_overall | 4.33 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | resolved | 0.0670 | 603.4 | 30 |  | hidden_content |  |
| `attrs-1575` | give_up | 0.0000 | 53.5 | 0 |  | policy:setup_workspace | Policy refused in setup_workspace: [tool_error] Error executing tool create_workspace: setup command failed ('pip install --group tests'): E |
| `cachetools-435` | give_up | 0.0748 | 470.4 | 29 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `humanize-205` | give_up | 0.0189 | 99.7 | 7 | loop_same_tool_call |  | Limit tripped in localize: loop_same_tool_call (read_file called 3x with identical arguments) |
| `marshmallow-2870` | give_up | 0.0889 | 291.1 | 33 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `more-itertools-1275` | resolved | 0.0477 | 717.4 | 25 |  | grounding:mentions |  |
| `python-tabulate-267` | resolved | 0.0457 | 324.3 | 34 |  |  |  |
| `toolz-602` | give_up | 0.0609 | 363.1 | 30 |  |  | Tests still failing after 3 attempt(s): 2 previously passing test(s) now fail: ['toolz/sandbox/tests/test_parallel.py::test_fold', 'toolz/te |
