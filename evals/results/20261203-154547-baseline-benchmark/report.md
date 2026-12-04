# Eval report: benchmark / baseline

config hash `70ea51d90b69`, git `a8ab65a`, started 2026-12-04T13:58:02, budget $2.0

| Metric | Value |
|---|---|
| tasks | 35 |
| ran | 28 |
| errors | 7 |
| skipped_budget | 0 |
| total_cost_usd | 0.8706 |
| mean_cost_usd | 0.0311 |
| p90_cost_usd | 0.0629 |
| mean_time_s | 339.6 |
| p90_time_s | 670.6 |
| mean_turns | 18.4 |
| mean_tool_calls | 13.9 |
| mean_attempts | 0.96 |
| give_up_rate | 0.714 |
| limit_trips | {'loop_same_tool_call': 4, 'loop_same_diff': 3, 'max_turns_per_node.edit': 4} |
| guard_overhead_cost_usd | 0.00138 |
| resolve_rate | 0.214 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.05 |
| resolve_rate_bugs | 0.3 |
| enhancements_rejected_rate | 0.875 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.951, 'google_genai:gemini-3.6-flash': 0.046, 'google_genai:gemini-3.8-flash': 0.004} |
| judge_mean_overall | 3.81 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0287 | 382.6 | 25 | loop_same_tool_call | hidden_content | Limit tripped in edit: loop_same_tool_call (search_code called 3x with identical arguments) |
| `arrow-1078` | give_up | 0.0422 | 563.0 | 31 | loop_same_diff | hidden_content | Limit tripped in verify: loop_same_diff (identical diff produced e3b0c44298fc1c14 again) |
| `arrow-1138` | give_up | 0.0004 | 19.1 | 2 |  | hidden_content, scope_router | Out of scope (feature_request): The issue asks to add a 'T' separator to an existing format constant, which is a request for new behavior. |
| `arrow-1221` | give_up | 0.0004 | 28.3 | 2 |  | hidden_content, scope_router | Out of scope (feature_request): The user is explicitly asking for a new parameter 'week_start' to be added to existing functions. |
| `arrow-996` | give_up | 0.0459 | 549.9 | 32 | loop_same_tool_call | hidden_content | Limit tripped in edit: loop_same_tool_call (read_file called 3x with identical arguments) |
| `attrs-1243` | give_up | 0.0005 | 12.7 | 2 |  | scope_router | Out of scope (feature_request): The issue asks for consistent support of lists across inner validators, which is a new feature/enhancement r |
| `attrs-1246` | give_up | 0.0005 | 18.0 | 2 |  | scope_router | Out of scope (feature_request): The issue asks for optional inner validators in deep_mapping, which is a request for new behavior. |
| `attrs-1400` | give_up | 0.0004 | 22.2 | 2 |  | scope_router | Out of scope (feature_request): The issue asks for a new feature to allow an attrs class instance as input to attrs.fields. |
| `attrs-1479` | give_up | 0.0005 | 29.8 | 2 |  | scope_router | Out of scope (question_support): The user is asking whether a specific behavior regarding field transformation aliases is expected or a feat |
| `attrs-1575` | give_up | 0.0372 | 523.6 | 29 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `cachetools-435` | give_up | 0.0864 | 352.0 | 27 | loop_same_tool_call |  | Limit tripped in edit: loop_same_tool_call (read_file called 3x with identical arguments) |
| `humanize-152` | verified | 0.0233 | 315.7 | 19 |  |  |  |
| `humanize-205` | give_up | 0.0508 | 419.3 | 28 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `humanize-333` | give_up | 0.0388 | 359.4 | 27 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `marshmallow-2868` | give_up | 0.0615 | 470.7 | 29 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced f72e92f289bf43ac again) |
| `marshmallow-2869` | give_up | 0.0308 |  | 16 |  |  | provider_unavailable: edit failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing |
| `marshmallow-2870` | give_up | 0.0188 |  | 16 |  |  | provider_unavailable: edit failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing |
| `marshmallow-2891` | give_up | 0.0692 | 517.8 | 30 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced 99c73e79b26b29ee again) |
| `marshmallow-2900` | give_up | 0.0404 | 437.8 | 30 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `marshmallow-2936` | give_up | 0.0629 | 310.7 | 32 | loop_same_tool_call |  | Limit tripped in edit: loop_same_tool_call (search_code called 3x with identical arguments) |
| `more-itertools-1041` | give_up | 0.0007 | 28.2 | 2 |  | scope_router | Out of scope (feature_request): The issue requests adding a new feature (`running_mean`) to the library. |
| `more-itertools-1152` | resolved | 0.0245 | 708.7 | 19 |  |  |  |
| `more-itertools-1275` | resolved | 0.0333 | 800.2 | 21 |  |  |  |
| `more-itertools-1277` | resolved | 0.0306 | 670.6 | 18 |  |  |  |
| `more-itertools-1284` | give_up | 0.0513 | 550.9 | 27 |  |  | Tests still failing after 3 attempt(s): 1 previously passing test(s) now fail: ['tests/test_more.py::BucketTests::test_list'] |
| `more-itertools-1344` | resolved | 0.0382 | 581.6 | 18 |  |  |  |
| `python-slugify-214` | verified | 0.0466 | 292.7 | 18 |  |  |  |
| `python-tabulate-182` | give_up | 0.0004 | 13.3 | 2 |  | scope_router | Out of scope (feature_request): The issue asks for a new feature to support a single string argument for colalign instead of a list. |
| `python-tabulate-242` | give_up | 0.0186 |  | 18 |  |  | provider_unavailable: edit failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing |
| `python-tabulate-267` | give_up | 0.0106 |  | 14 |  |  | provider_unavailable: edit failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing |
| `python-tabulate-305` | give_up | 0.0603 |  | 26 |  |  | provider_unavailable: edit failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing |
| `python-tabulate-307` | resolved | 0.0333 | 304.6 | 21 |  | grounding:mentions |  |
| `python-tabulate-332` | give_up | 0.0004 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently expe |
| `toolz-409` | resolved | 0.0220 | 225.5 | 17 |  |  |  |
| `toolz-602` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently exper |
