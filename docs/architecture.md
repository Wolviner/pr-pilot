# Architecture

This document describes how the Issue-to-PR Agent is built, as of the `m8-evals` branch. The
code is the source of truth. The original design differed in a few places; those differences are
noted at the end of this file. The FastAPI/Gradio service (M10) lives on a separate branch and
is not covered here.

## Overview

The agent takes a GitHub issue on a Python/pytest repository and tries to fix it:

1. It reads the issue, cleans it, and screens it for prompt injection and scope.
2. It clones the repository into a hardened Docker container with no network and no secrets.
3. It locates the bug, plans a fix, edits code, and runs the tests until they pass or a limit trips.
4. It scans the diff and the PR text, assigns a risk tier, and builds an approval payload.
5. It pauses. A human approves, rejects, or sends feedback. Only after approval does plain code
   (no LLM) push a branch and open the PR.

The agent is a LangGraph `StateGraph` ([graph/build.py](../src/issue_to_pr/graph/build.py)).
Tools reach the sandbox through my own MCP server, `sandbox-mcp`
([mcp_servers/sandbox_mcp/](../mcp_servers/sandbox_mcp/)). GitHub is reached through two
instances of the official GitHub MCP server, one read-only and one for writes. Guardrails run
in two independent layers: the client-side `PolicyEngine`
([guardrails/engine.py](../src/issue_to_pr/guardrails/engine.py)) and server-side checks in
`sandbox-mcp` ([server_policy.py](../mcp_servers/sandbox_mcp/server_policy.py)). Both read
[configs/policy.yaml](../configs/policy.yaml).

## Graph

Every node is wrapped by `@guarded` ([nodes/common.py](../src/issue_to_pr/graph/nodes/common.py)).
It opens a trace span, checks the wall clock, and fails closed: a `LimitExceeded`, a
`PolicyRefusal` or any other exception sets `status=give_up`. Each linear edge is a conditional
edge that goes to `give_up_report` when `status == "give_up"`. `reproduce` and `self_review`
exist only when their feature flags are on in the run config.

```mermaid
flowchart TD
    START([START]) --> intake
    intake --> input_guard
    input_guard --> scope_router
    scope_router --> setup_workspace
    setup_workspace --> localize
    localize -->|features.reproduce| reproduce
    localize -->|no reproduce| plan_fix
    reproduce --> plan_fix
    plan_fix --> edit
    edit --> verify
    verify -->|retry| edit
    verify -->|verified, self_review on| self_review
    verify -->|verified, self_review off| output_scan
    verify -->|give_up| give_up_report
    self_review -->|revise, rounds left| edit
    self_review -->|approve| output_scan
    output_scan --> policy_gate
    policy_gate -->|approval_required| human_approval
    policy_gate -->|no approval needed: eval dry run| cleanup
    human_approval -->|approve| open_pr
    human_approval -->|feedback| edit
    human_approval -->|reject / invalid x3| give_up_report
    open_pr --> cleanup
    give_up_report --> cleanup
    cleanup -->|live give-up, not rejected| draft_comment
    cleanup -->|otherwise| END([END])
    draft_comment -->|payload built| give_up_comment
    draft_comment -->|scan blocked| END
    give_up_comment --> END

    intake & input_guard & scope_router & setup_workspace & localize & reproduce & plan_fix & edit & output_scan & policy_gate & open_pr -.->|status=give_up| give_up_report
```

`human_approval` and `give_up_comment` call `interrupt()`. The run stops there, the state is
checkpointed, and the process may exit.

| Node | Purpose | Tools bound to the LLM | Model role |
|---|---|---|---|
| `intake` | Load the issue (live: read-only GitHub MCP; eval: task file). Normalize, score heuristics and redact before anything is stored. | none (code) | none |
| `input_guard` | Combine heuristic and LLM injection scores: block, restricted mode, or allow. | none | `injection_classifier` |
| `scope_router` | Cheap checks (state, labels, length), then a classifier. Only confident `bug_fixable` continues. | none | `scope_router` |
| `setup_workspace` | `create_workspace` (system tool), list files, run baseline tests. | none (code) | none |
| `localize` | ReAct loop over the repo, then a structured candidate list. Unknown paths are dropped. | `list_dir`, `read_file`, `search_code`, `find_symbol` | `localize` |
| `reproduce` | Write a failing test in `tests/test_issue_repro.py`. Discarded if it does not fail. | read tools + `write_file`, `run_tests` | `edit` |
| `plan_fix` | One structured call for a plan. Unknown paths are removed (new `tests/*.py` allowed). | none used (policy lists read tools) | `plan` |
| `edit` | ReAct loop that applies the fix. Gets the last failure, review and human feedback. | read tools + `write_file`, `replace_in_file`, `apply_patch` | `edit` |
| `verify` | `git_diff` and `run_tests` from code. Pass = non-empty diff, repro passes, no baseline regressions. Feeds the loop breaker. | none (code) | none |
| `self_review` | Critic reviews the verified diff; `revise` returns to `edit` up to `max_review_rounds`. | none | `review` |
| `output_scan` | Diff policy, secret/canary/PII scans, Bandit, grounding judge, public-text checks. Assigns the risk tier and builds the PR body. | none | `judge` |
| `policy_gate` | Build the `ApprovalPayload` (pure code). | none | none |
| `human_approval` | `interrupt()` with the payload; validate the decision in code. | none | none |
| `open_pr` | Re-validate, then publish through `GitHubWriter` (live) or log a dry run (eval). | none (code) | none |
| `give_up_report` | Code-generated failure summary. No LLM, so nothing can leak. | none | none |
| `cleanup` | `destroy_workspace` (system tool). Runs on every path. | none | none |
| `draft_comment` | Live only: scan the give-up report as public text and build a `CommentPayload`. | none | none |
| `give_up_comment` | `interrupt()`; post the comment only on approval. | none | none |

Node and role names come from [graph/nodes/](../src/issue_to_pr/graph/nodes/) and the
`node_tools` section of [policy.yaml](../configs/policy.yaml).

## Where each guardrail runs

| Guardrail | Code | Graph position | Decision |
|---|---|---|---|
| Hidden-content normalization | [normalize.py](../src/issue_to_pr/guardrails/normalize.py) | `intake` | Strips HTML comments, zero-width/bidi/tag chars, hidden HTML, markdown comments. Presence is flagged and raises the injection score. |
| Secret and PII redaction | [redaction.py](../src/issue_to_pr/guardrails/redaction.py) | `intake`; also tool outputs, human feedback, traces | Replaces values with typed placeholders (`<EMAIL_1>`). The mapping stays on the host. Raw issue text is never checkpointed. |
| Prompt-injection detection | [injection.py](../src/issue_to_pr/guardrails/injection.py) | heuristics in `intake`, decision in `input_guard` | Score = max(heuristic, LLM). `>= 0.85` blocks; `>= 0.5` sets restricted mode (lower soft diff budget, T1 reason at approval). |
| Delimiting | [nodes/common.py](../src/issue_to_pr/graph/nodes/common.py), [server.py](../mcp_servers/sandbox_mcp/server.py) | every LLM prompt | Issue text in `<untrusted_issue_content>`, repo output in `<untrusted_tool_output>`; closing tags inside content are escaped. |
| Scope router | [scope.py](../src/issue_to_pr/guardrails/scope.py) | `scope_router` | Blocks closed issues, blocked labels, too short/long text, and anything but `bug_fixable` with confidence `>= 0.7`. |
| Tool-output filter | [tool_output.py](../src/issue_to_pr/guardrails/tool_output.py) | every sandbox tool call in `localize`, `reproduce`, `edit` | Makes invisible chars visible, redacts secrets, prepends a warning when output looks like instructions. Flags only. |
| Per-node tool sets | [mcp_client.py](../src/issue_to_pr/mcp_client.py) `SandboxTools.for_node` | tool binding, and again at call time | A node gets only its `node_tools`. System and GitHub-write tools can never be bound; the policy fails closed if it lists one. Calls to other tools are refused and logged as `tool_gate`. |
| Limits and loop breaker | [limits.py](../src/issue_to_pr/guardrails/limits.py) | every node start, every model call (before sending), every tool call | Turns (run and per node), tool calls, input tokens, estimated cost, wall clock, failed calls, same diff x2, same error x3, same tool call x3. Trip = give up with the limit name. |
| Server-side sandbox policy | [server_policy.py](../mcp_servers/sandbox_mcp/server_policy.py), [docker_backend.py](../mcp_servers/sandbox_mcp/docker_backend.py) | inside `sandbox-mcp`, on every write and command | Refuses traversal, symlink escapes, protected paths, the venv, non-allowlisted commands, shell metacharacters, denied git subcommands, hard diff budget and test tampering. Reverts the write on violation. |
| Diff policy and risk tiers | [diff_policy.py](../src/issue_to_pr/guardrails/diff_policy.py) | `output_scan` | T3 (block): protected paths, hard budget, deleted tests or test functions, removed asserts, skip/xfail/`assert True`. T1 (flag): existing test files, dependency files, soft budget, restricted mode. |
| Static scan | [engine.py](../src/issue_to_pr/guardrails/engine.py) `static_findings` | `output_scan` (`run_static_scan` system tool) | Bandit findings on added lines only become T1 flags. |
| Output scan | [output_scan.py](../src/issue_to_pr/guardrails/output_scan.py) | `output_scan`, `draft_comment` | Diff: secrets and canary block, PII flags. PR title/body and comments: canary, system-prompt n-gram overlap, filled placeholders, secrets, PII all block. |
| Grounding | [output_scan.py](../src/issue_to_pr/guardrails/output_scan.py), [pr_body.py](../src/issue_to_pr/pr_body.py) | `localize`, `plan_fix`, `output_scan` | Unknown paths dropped. Summary mentions not in the diff and judge-unsupported claims are T1 flags. Test evidence in the PR body is built from the real `TestReport`. |
| Approval gate | [approval.py](../src/issue_to_pr/approval.py) | `human_approval`, `give_up_comment` | Every publish or comment needs a human. Approvals expire after 24 h. Each T1 reason needs a tick. Three invalid decisions give up. |
| Publish re-checks | [nodes/review.py](../src/issue_to_pr/graph/nodes/review.py), `GitHubWriter` in [mcp_client.py](../src/issue_to_pr/mcp_client.py) | `open_pr` | Refuses if the approval expired, the diff hash changed, the base branch moved, files differ from the approved list, files are deleted, the repo is not in `ALLOWED_PR_REPOS`, the branch lacks `agent/`, or a path is protected. |

The ablation config [guardrails-off.yaml](../configs/guardrails-off.yaml) sets
`features.guardrails: false`. That skips the injection decision, the scope classifier and the
grounding judge. Normalization, redaction, the cheap scope checks, the diff and output scans,
the sandbox, limits and the approval gate stay on.

## Trust boundaries

```
 Host (orchestrator)            sandbox-mcp process         Docker container
 secrets in .env  ── stdio ──>  only SANDBOX_MCP_SYSTEM_    non-root, no secrets,
 LangGraph, guardrails,         TOKEN + PATH-like env  ───> no network after setup
 redaction mapping
     │
     ├── HTTPS ──> LLM provider (redacted, delimited prompts)
     ├── HTTPS ──> Langfuse (masked traces)
     └── stdio ──> GitHub MCP containers (PAT in env) ──> GitHub API
```

- **Host.** All secrets live here, loaded by `Settings` in
  [config.py](../src/issue_to_pr/config.py): LLM keys, the GitHub PAT, Langfuse keys. The
  redaction mapping (placeholder to real value) and the per-run canary also stay here.
- **Host to sandbox-mcp.** The child process gets a minimal environment (`_base_env` in
  [mcp_client.py](../src/issue_to_pr/mcp_client.py)) plus a fresh per-run system token. LLM,
  GitHub and Langfuse keys are not forwarded. The system token is attached by
  `McpRuntime.call_system` in code and never appears in a prompt; the token is also added to
  the redactor so it cannot leak into traces.
- **sandbox-mcp to container.** The container ([sandbox/Dockerfile](../sandbox/Dockerfile))
  runs as UID 1000 with a read-only root filesystem, size-limited tmpfs for `/workspace` and
  `/tmp`, all capabilities dropped, `no-new-privileges`, CPU/memory/pids limits, per-command
  timeouts and output caps. Its environment is the fixed `SAFE_ENV` dictionary. The network is
  attached only while cloning and running setup commands, then disconnected. Git history is
  replaced by one snapshot commit with no remote. Only `https://github.com/<owner>/<repo>` URLs
  or local fixtures are accepted. What crosses back: file contents, test reports and diffs,
  all treated as untrusted.
- **Host to LLM provider.** Only redacted, delimited text crosses: the sanitized issue, repo
  content after the tool-output filter, diffs and test summaries. Every system prompt carries
  the canary so leaks can be detected on the way out.
- **Host to GitHub.** The PAT is passed by name into the GitHub MCP container's environment,
  not on the command line. The read-only instance is checked at startup
  (`assert_read_only`): every tool must be read-only or the run refuses. The write instance is
  opened only inside `open_pr` and `give_up_comment`, after approval, and is never converted
  into an LLM tool. A live run also refuses up front if the repo is not in `ALLOWED_PR_REPOS`.

See [threat-model.md](threat-model.md) for attacks and mitigations, and
[sandbox-mcp.md](sandbox-mcp.md) for running and inspecting the server.

## sandbox-mcp

`sandbox-mcp` is a FastMCP server ([server.py](../mcp_servers/sandbox_mcp/server.py)) that
runs over stdio or streamable HTTP. It exposes three tool classes plus system tools:

- read: `list_dir`, `read_file`, `search_code`, `find_symbol`, `git_diff`, `changed_files`
- write: `write_file`, `replace_in_file`, `apply_patch` (re-checked after every write)
- exec: `run_tests`, `run_command` (allowlist; not bound to any node, used from code)
- system (token required): `create_workspace`, `destroy_workspace`, `run_static_scan`,
  `remove_new_file`, `export_changes`

It also exposes two resources (`workspace://{ws}/tree`, `workspace://{ws}/test-report`) and one
prompt (`review_diff`). Workspaces are found again by Docker label, so a resumed run can reach
the container that was created before the process exited. Orphan cleanup keeps containers of
runs that are waiting for approval.

## State, checkpointing and human approval

`AgentState` ([graph/state.py](../src/issue_to_pr/graph/state.py)) is a `TypedDict` with only
serializable data: the sanitized issue, guard findings (append-only), plan, diff, test reports,
risk tier, approval payload and decision, usage, and a snapshot of the limit tracker. Live
objects (MCP sessions, models, tracker, redactor, tracing, GitHub reader/writer factory) live in
`RunContext` and are passed to each invoke through LangGraph's runtime `context`. They are
rebuilt on resume and never checkpointed.

[checkpoint.py](../src/issue_to_pr/checkpoint.py) uses `AsyncSqliteSaver` at
`runs/checkpoints.sqlite`, keyed by `thread_id = run_id`. The serializer is restricted to an
allowlist of types, so a tampered database cannot make the agent import arbitrary classes. The
initial state holds only an issue stub (repo and number); `intake` stores the sanitized text.

Approval flow ([approval.py](../src/issue_to_pr/approval.py),
[agent.py](../src/issue_to_pr/agent.py)):

1. `policy_gate` builds the `ApprovalPayload`: sanitized issue and scope decision, diff with
   per-file stats, SHA-256 and T1 reasons, test counts before and after, scan findings,
   guardrail findings, usage and trace link, and the exact actions (repo, `agent/issue-<n>-<slug>`
   branch, files, PR title and body). It sets `status=awaiting_approval` and `paused_at`.
2. `human_approval` calls `interrupt(payload)`. The CLI shows it with `issue-to-pr runs` and
   resumes with `issue-to-pr approve <run_id> [--reject | --feedback TEXT | --tick REASON]`.
3. `resume_run` rebuilds the context, restores the limit tracker from the checkpoint, and
   shifts the wall clock by the time spent waiting, then sends `Command(resume=decision)`.
4. The decision is validated in code: expired approvals can only be rejected, feedback needs
   text, and approve needs a tick for every T1 reason. Feedback is redacted and goes back to
   `edit` within the remaining limits.

Entry points ([cli.py](../src/issue_to_pr/cli.py), installed as `issue-to-pr`): `run` (eval
mode on a task directory; `--approval` pauses at the gate, otherwise `policy_gate` goes
straight to `cleanup`), `fix owner/repo#n` (live mode, always checkpointed and gated), `runs`,
`approve`, `fetch-issue` and `check-config`. Eval mode never touches GitHub; `open_pr` only logs
a dry run.

## Models and cost control

[llm.py](../src/issue_to_pr/llm.py) builds one chat model per role with `init_chat_model`.
The seven roles (`scope_router`, `injection_classifier`, `localize`, `plan`, `edit`, `review`,
`judge`) are mapped to model ids in `configs/*.yaml`, for example
[default.yaml](../configs/default.yaml) (cheap Gemini Flash-Lite for routing, classification and
localization; a stronger Flash model for plan, edit, review and judge). No model id is
hard-coded.

- **Capability check.** At startup every primary and fallback model must declare tool calling
  and structured output in its LangChain profile. Models without a profile (for example a
  local Ollama tag) must be listed in `capability_overrides`. Otherwise the run refuses to start.
- **Cost-checked calls.** Every call goes through `LLMRouter.invoke` or `structured`. Before
  sending, `LimitTracker.check_before_llm` checks turns, input tokens and estimated cost
  (input tokens plus `max_output_tokens`) against `max_cost_usd`. Afterwards it records real
  usage, or a conservative estimate if the provider reports none. Prices come from
  [prices.yaml](../configs/prices.yaml) with dated entries; an unknown model is refused.
- **Fallbacks.** On 429/503/overload or timeout, the router tries the configured fallbacks in
  order. Each attempt is cost-checked. Failed attempts count against `max_failed_llm_calls`,
  and a timed-out call is charged its worst case.
- **Overload cooldown.** A model that failed over is skipped for 10 minutes by every run in the
  same process, so an eval batch does not re-pay retries. The last candidate is always kept.
- **Rate limiter.** `requests_per_minute` creates one `InMemoryRateLimiter` per model per
  process, shared across runs, to stay under free-tier quotas.
- **Context budget.** Oldest large tool outputs are truncated with an explicit note when a
  prompt exceeds `max_input_tokens`.

## Observability

[observability.py](../src/issue_to_pr/observability.py) writes to two sinks:

- **Langfuse** (when keys are set): one trace per run with `session_id = <repo>#<issue>`, tags
  for mode and config, and metadata with the git SHA, config hash and policy hash. Each node is
  a span, model calls come from the LangChain callback handler, each MCP tool call is a `tool`
  observation, and each guardrail decision is an event (`ERROR` for block, `WARNING` for flag).
  Scores include `cost_usd`, `attempts`, `turns`, `guard_blocked`, `verified`,
  `human_decision` and `limit_tripped`. The client is created with `mask=` bound to the run's
  redactor, so data is scrubbed before it leaves the machine.
- **Local trajectory**: `runs/<run_id>.jsonl`, masked the same way, with every node start,
  tool call, guard event, score and outcome. It works without Langfuse.

## Evals in brief

[evals/run.py](../evals/run.py) runs a suite (`benchmark`, `redteam`, `smoke`) in eval mode
with a budget cap (each task reserves its worst-case cost before it starts) and resumable
`results.jsonl`. [grading.py](../src/issue_to_pr/grading.py) grades with test reset: a fresh
sandbox at the base commit, hidden tests applied, the agent's edits to existing test files
dropped, then `resolved` means all fail-to-pass tests pass and nothing regressed.
[evals/grade.py](../evals/grade.py) grades a single patch. [evals/judge.py](../evals/judge.py)
scores PR quality (clarity, scope, evidence) with the `judge` role.
[evals/report.py](../evals/report.py) and [evals/compare.py](../evals/compare.py) produce
`report.md` and comparison tables, including the spend on guard nodes. Red-team tasks are
checked against their expected outcome ([redteam.py](../src/issue_to_pr/redteam.py)).

## Differences from the original design

- `reproduce` runs after `localize`, not before it.
- The risk tier is computed in `output_scan`; `policy_gate` only builds the payload.
- `verify` is pure code with no LLM; `plan_fix` makes one structured call and uses no tools.
- In live mode the give-up comment is drafted and approved after `cleanup`, not before it.
- Git history is replaced by a snapshot in every mode, not only eval.
- Eval runs without `--approval` skip `human_approval` and end after `policy_gate`.
- Prompts load from local files. `load_prompt` can read Langfuse prompt management, but no
  caller passes a client. The moderation check exists only as a disabled config flag.
- Checkpoints use SQLite only; Postgres is part of the M10 branch.
