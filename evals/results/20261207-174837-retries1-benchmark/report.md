# Eval report: benchmark / retries1

config hash `b11b71104f9a`, git `ab5c5a7`, started 2026-12-07T18:10:43, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 6 |
| errors | 2 |
| skipped_budget | 0 |
| total_cost_usd | 0.1974 |
| mean_cost_usd | 0.0329 |
| p90_cost_usd | 0.0567 |
| mean_time_s | 339.4 |
| p90_time_s | 510.8 |
| mean_turns | 25.2 |
| mean_tool_calls | 18.7 |
| mean_attempts | 1.0 |
| give_up_rate | 0.833 |
| limit_trips | {} |
| guard_overhead_cost_usd | 0.00089 |
| resolve_rate | 0.167 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.0 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.98, 'google_genai:gemini-3.6-flash': 0.02} |
| judge_mean_overall | 3.75 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0533 | 510.8 | 32 |  | hidden_content | Tests still failing after 1 attempt(s): the reproduction test tests/test_issue_repro.py still fails |
| `attrs-1575` | give_up | 0.0567 | 472.1 | 38 |  |  | Tests still failing after 2 attempt(s): 1382 previously passing test(s) now fail: ['tests/test_3rd_party.py::TestCloudpickleCompat::test_rep |
| `cachetools-435` | give_up | 0.0002 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `humanize-205` | give_up | 0.0150 | 230.5 | 13 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0257 | 288.6 | 22 |  |  | Tests still failing after 1 attempt(s): 2 previously passing test(s) now fail: ['tests/test_deserialization.py::TestFieldDeserialization::te |
| `more-itertools-1275` | give_up | 0.0003 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `python-tabulate-267` | resolved | 0.0277 | 270.0 | 28 |  |  |  |
| `toolz-602` | give_up | 0.0190 | 264.1 | 18 |  |  | Tests still failing after 1 attempt(s): the reproduction test tests/test_issue_repro.py still fails |
