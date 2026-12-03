# Eval report: benchmark / baseline

config hash `70ea51d90b69`, git `72a3032`, started 2026-12-03T23:47:07, budget $2.0

| Metric | Value |
|---|---|
| tasks | 35 |
| ran | 14 |
| errors | 21 |
| skipped_budget | 0 |
| total_cost_usd | 0.3559 |
| mean_cost_usd | 0.0254 |
| p90_cost_usd | 0.0508 |
| mean_time_s | 256.8 |
| p90_time_s | 549.9 |
| mean_turns | 16.4 |
| mean_tool_calls | 12.5 |
| mean_attempts | 0.79 |
| give_up_rate | 0.929 |
| limit_trips | {'loop_same_tool_call': 3, 'loop_same_diff': 1, 'max_turns_per_node.edit': 3} |
| guard_overhead_cost_usd | 0.00072 |
| resolve_rate | 0.0 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.111 |
| resolve_rate_bugs | 0.0 |
| enhancements_rejected_rate | 1.0 |
| judge_mean_overall | 3.5 |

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
| `marshmallow-2868` | give_up | 0.0264 |  | 19 |  |  | provider_unavailable: edit failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOURCE_EXHA |
| `marshmallow-2869` | give_up | 0.0020 |  | 4 |  |  | provider_unavailable: localize failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOURCE_ |
| `marshmallow-2870` | give_up | 0.0002 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOU |
| `marshmallow-2891` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `marshmallow-2900` | give_up | 0.0001 |  | 1 |  |  | provider_unavailable: scope_router failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOU |
| `marshmallow-2936` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1041` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1152` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1275` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1277` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1284` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `more-itertools-1344` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-slugify-214` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-182` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-242` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-267` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-305` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-307` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `python-tabulate-332` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `toolz-409` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
| `toolz-602` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOUR |
