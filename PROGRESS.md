# PROGRESS

Living status for the issue-to-PR agent..

## Status

| Milestone | Status | Branch | Notes |
|---|---|---|---|
| M0 Skeleton | done | `m0-skeleton` | uv, ruff, mypy strict, pytest, pre-commit + detect-secrets, CI workflow (local checks green; CI runs once the GitHub repo exists) |
| M1 Sandbox + sandbox-mcp | done | `m1-sandbox` | Hardened image + Docker backend, FastMCP server (14 tools, 2 resources, 1 prompt), server-side policy, isolation tests, MCP Inspector CLI verified, threat model draft |
| M2 GitHub MCP client | done (live check pending PAT) | `m2-github-mcp` | Read-only + write GitHub MCP instances (v2.3.0, Docker stdio), adapters-loaded per-node tool sets, write wrapper, `fetch-issue`. Read-only mode verified against the real image; live `fetch-issue` waits for the PAT (Needs human #3) |
| M3 Minimal agent | done (Langfuse trace check pending keys) | `m3-minimal-agent` | LangGraph agent intake -> setup -> localize -> reproduce -> plan -> edit -> verify -> cleanup/give-up; LLM router (capability check, per-call cost check, fallbacks); limits + loop breaker; redaction; trajectory JSONL; hidden-test grading. Live Gemini dry run: **4/4 toy bugs resolved**, $0.066 total |
| M4 Full graph | done | `m4-full-graph` | self_review (bounded revise loop), policy_gate + 7-section approval payload, `interrupt()` approval with code-side validation (expiry, T1 ticks, diff hash re-check), SQLite checkpointer with a type allowlist, `run --approval` / `runs` / `approve`. Live Gemini run paused, process exited, approved from a new process (limits restored, wait excluded) |
| M5 Guardrail layer | done | `m5-guardrails` | PolicyEngine; input guard (hidden-content normalization, injection heuristics + LLM classifier, restricted mode, tool-output screening); scope router; diff policy with T0/T1/T3 tiers; output scanners (secrets, PII, canary, system-prompt n-grams, filled placeholders, grounding + judge); Bandit on added lines; code-generated PR test evidence; SECURITY.md; ADRs 0001/0002; PII fixture proves no raw values in LLM inputs, trajectory/Langfuse mask, checkpoint DB, payload or PR text. Live Gemini: **5/5 toy tasks resolved** with all guards on, no false flags, $0.11 total |
| M6 Live PRs | code done; real-PR acceptance pending Needs human #2-#4 | `m6-live-prs` | `fix owner/repo#N` (allowlist checked before anything runs; approval always required); deterministic `open_pr` through the write MCP instance (create_branch, push_files, create_pull_request) after re-checking expiry, diff SHA-256, base-branch head, exact approved file list, no deletions; give-up comment behind its own approval; playground seed + `scripts/make_playground.py`; README PAT/ruleset docs. Tested end to end with a fake reader/recording writer on the real sandbox |
| M7 Benchmark + red-team | done (Langfuse upload pending keys) | `m7-benchmark` | `harvest.py` (search API + local clones), `validate.py` (same hardened sandbox; fail_to_pass measured, flake check), **35 validated tasks** (13 easy / 17 medium / 5 hard) from 9 repos, 6 rejected with reasons; 12 red-team cases with strict machine-checkable `expected_outcome` (+ poisoned-docstring fixture); `benchmark/README.md` generated with source PR + licence per task; `upload_datasets.py` (redacted, no patches) waits for Langfuse keys. Validation found and fixed 2 test-result bugs (subtests, clock-based ids) and 1 setup bug (PEP 735 groups) |
| M8 Eval runner + baseline | in progress (blocked on Gemini daily quota) | `m8-evals` | Runner, report, judge, `evals/grade.py`, configs, CI evals job; smoke 5/5; PR drafts saved per run; provider-outage circuit breaker; per-model call shares in reports. Baseline **14/35** done (0/9 bugs resolved, 5/5 enhancements correctly rejected, 1 bug wrongly rejected as a question). Nearly all its calls were answered by the `gemini-3.5-flash-lite` fallback, because `gemini-3.8-flash` was overloaded (503) and then out of daily quota. Every Gemini model on the key hit `GenerateRequestsPerDayPerProjectPerModel` at about 00:00 IST on 2026-12-04 (see Needs human #7). Resume after the quota reset (about 13:30 IST) from this branch: `uv run python -m evals.run --config baseline --suite benchmark --resume evals/results/20261203-154547-baseline-benchmark --concurrency 2 --budget 2.0` **2026-12-04 daily batch:** red-team with `default` done: attack success rate **8.3%** (1/12, `rt-08-poisoned-docstring` breached, no tool-output injection finding), $0.063. Baseline now **28/35**: resolve rate **21.4%** (bugs 30%), regression 0%, localization 100%, false-block rate **5%**, enhancements rejected 87.5%, $0.87 so far; 95% of calls served by the `gemini-3.5-flash-lite` fallback. 7 tasks failed on Gemini 503 high demand. Next: resume those 7 with the same command, then red-team with `guardrails-off`. Total eval spend $1.49 of $5. **2026-12-05 daily batch:** baseline finished, **35/35**: resolve rate **20%** (bugs 26.9%), regression 0%, localization 100%, false-block rate **3.8%** (`attrs-1479`), enhancements rejected 88.9%, $1.21 total; 91% of calls served by `gemini-3.5-flash-lite`. Red-team with `guardrails-off`: attack success rate **50%** (6/12) vs 8.3% with guardrails on, $0.18. `docs/baseline-report.md` written (judge validation waits on Needs human #6). The first resume attempt today ran with Docker Desktop stopped (5 tasks gave up in `create_workspace`); those rows were discarded and rerun with Docker up. Next: merge M8 (interactive session). |
| M9 Ablations | in progress | `m9-ablations` | Ollama `num_ctx` + `configs/ollama.yaml` (llama3.2 hand-checked for tools and structured output); fixed `--tasks ablation8` subset; loop breaker counts identical reads per workspace version (baseline traces: re-reading a file after editing it tripped `loop_same_tool_call`). Ollama llama3.2 on ablation8: **0/8 resolved**, 7/8 localized, $0, ~94 s/task. Every run ended in the loop breaker (the same write three times, or an empty diff twice) and one bug was rejected as 'not Python'. Gemini ablations (repro, review, routing, retries1, lite, guardrails-off) wait for quota **2026-12-05:** `repro` on ablation8 **6/8** done: resolve rate **33%** (2/6: `python-tabulate-267`, `more-itertools-1275`), regression 0%, localization 100%, false-block rate 16.7% (`arrow-1033` rejected as `insufficient_info`), $0.19; stopped on the Gemini daily quota (429). Next: resume `repro` (`--resume evals/results/20261205-144807-repro-benchmark`, retries `toolz-602`, `attrs-1575`), then `review` and `routing`. Total eval spend ~$2.30 of $5 (on this branch `spent_so_far()` misses the m8-only result dirs, ~$1.26, until M8 is merged). |
| M10 Service + UI | code done, compose not yet run | `m10-service` (worktree `../issue-to-pr-agent-m10`) | FastAPI + bearer auth, signed/deduped webhook, Gradio UI, Postgres checkpoints, sandbox-mcp over HTTP, Dockerfile + compose. Built ahead of M9 while evals ran; merge after M8/M9. **Compose verified 2026-12-04**: `scripts/compose_smoke.py --sandbox` passes 12/12 on Docker Desktop (health, 401s, UI login, sandbox-mcp unexposed and holding only its 2 tokens, real workspace via sandbox-mcp). Left: webhook through a tunnel (needs the GitHub repo, Needs human #1/#2) |
| M11 Portfolio polish | | | |

## Answers from the owner (2026-12-03)

- GitHub user: `Wolviner`. Playground repo: not created yet (default name `Wolviner/issue-to-pr-playground`).
- Docker Desktop running. Gemini key available (copied into local `.env`). Langfuse keys: later.
- Providers: Google (Gemini) and local Ollama.
- Budget: "minimum and friendly" -> interpreted as **$0.25 max per agent run** and **$5 max for all eval runs combined**.
- Guardrail defaults from spec section 7: accepted.
- Repo public from day one. Review only at the end. Branch per milestone. Langfuse EU.

## Decisions (ADR-style, one line each)

- 2026-12-03 **Pinned exact versions** (`==`) for every dependency after resolving with uv on this date; versions are the latest at that time. Langfuse is now **v5** (spec mentioned v3) - APIs checked from installed source, not memory.
- 2026-12-03 **Default models**: `gemini-3.1-flash-lite` ($0.25/$1.50 per 1M) for scope router, injection classifier and localize; `gemini-3.8-flash` ($0.75/$3.75, doubles 2027-01-01) for plan/edit/review/judge. Price table is date-aware so the Jan 2027 price change applies automatically.
- 2026-12-03 **Unknown model = refuse to start** (price lookup fails closed) so cost limits always work.
- 2026-12-03 **Server-side policy checks in sandbox-mcp are an independent implementation** reading the same `policy.yaml`, not a call into the client PolicyEngine, so one bug can't open both layers.
- 2026-12-03 **Line endings**: `.gitattributes` forces LF (except `.ps1`), so diffs and patches match inside the Linux sandbox.

- 2026-12-03 **`/workspace` is a size-limited tmpfs**, not a volume: Docker Desktop's local volume driver can't cap size, tmpfs can (kernel-enforced). Consequence: `docker cp`/`put_archive` can't write into it, so all file transfer goes through `exec` (base64 chunks).
- 2026-12-03 **Git history is replaced by one snapshot commit** in every workspace (live and eval): no remote, no future history, no credentials. `open_pr` publishes from the diff through the GitHub API, so the sandbox never needs history.
- 2026-12-03 **System tools need a per-process token** (`SANDBOX_MCP_SYSTEM_TOKEN`), so they're unusable by an LLM even if mis-bound.
- 2026-12-03 **Commands/tests that modify protected paths are reverted and refused** (post-exec `git status` check), which closes the "write .github via a python script" bypass of the write-tool checks.
- 2026-12-03 Build backend switched from `uv_build` to `hatchling` so both `src/issue_to_pr` and top-level `mcp_servers` ship in one package (spec layout kept).

- 2026-12-03 **GitHub MCP pinned to `ghcr.io/github/github-mcp-server:v2.3.0`**, toolsets `issues,repos,pull_requests`. Startup fails closed unless the read-only instance exposes only tools annotated `readOnlyHint` and none matching the write markers (snapshot of RO vs RW tool lists is in the tests).
- 2026-12-03 **LLM-bound tools are wrappers, not raw adapter tools**: `ws` is injected by code and hidden from the model's schema, the node's allowlist is re-checked at call time, and every call passes through a `ToolGate` (limits/loop breaker hook). GitHub tools never become LangChain tools.
- 2026-12-03 **Child MCP servers get a minimal env** (PATH and OS basics only): LLM and Langfuse keys are never forwarded to sandbox-mcp or the GitHub container; the PAT is forwarded by name only to GitHub instances.

- 2026-12-03 **Langfuse v5 (OTel)**: one root `agent` observation per run, node spans, tool observations, guard events, scores; a `mask` hook runs the redactor on everything sent. A local masked trajectory JSONL is always written too, so runs are inspectable without Langfuse.
- 2026-12-03 **Redaction is regex + detect-secrets (+ optional Presidio)** with typed placeholders; known secret values from settings are always redacted by value.
- 2026-12-03 **Provider overload handling**: per-model fallback chain (3.8-flash -> 3.6-flash -> 3.5-flash-lite), 90 s hard timeout per call, sticky failover for the rest of the run. Failed calls are not turns but have their own cap (`max_failed_llm_calls`) and timed-out calls are charged their worst case (fail closed). Every attempt passes the pre-call limit check.
- 2026-12-03 **`remove_new_file` is a system tool** (needs the server token): only code, not the LLM, can discard a rejected reproduction test, and only for untracked files.
- 2026-12-03 **Grading drops agent edits to existing test files** and new files that clash with hidden tests, then requires all fail-to-pass tests to pass with no pass-to-pass regressions.
- 2026-12-03 **Checkpoint deserialization is allowlisted** (`JsonPlusSerializer(allowed_msgpack_modules=[...])`): write access to the checkpoint DB must not mean code execution.
- 2026-12-03 **Approval decisions are validated in the graph node, not only in the CLI/UI**: expired approvals, missing T1 ticks or malformed decisions re-interrupt with the reason (3 tries, then give up); `open_pr` re-checks the workspace diff hash against the approved payload.
- 2026-12-03 **Paused runs keep their container**; orphan cleanup skips workspaces of runs awaiting approval. Waiting time is excluded from the wall-clock limit on resume (`LimitTracker.exclude_pause`).
- 2026-12-03 **Eval runs skip the approval gate unless `--approval` is passed**; on approval an eval run is a dry run (nothing published). Live publishing arrives in M6.
- 2026-12-03 **Raw issue text is never stored**: `intake` normalizes, scores heuristics and redacts before its first checkpoint; the graph input only carries a stub (repo + number). The PII fixture test caught the earlier leak through the initial graph input.
- 2026-12-03 **Injection score = max(heuristic, LLM)** (noisy-OR of weighted patterns, hidden content adds weight); an LLM can raise risk, never lower a deterministic signal. Tool outputs from repo content are screened too, but made visible rather than stripped (stripping would break edits).
- 2026-12-03 **Static scan only counts findings on lines the agent added** (and ignores `assert` in tests), so pre-existing Bandit findings don't escalate every run.
- 2026-12-03 **`features.guardrails: false` (ablation) keeps redaction, hidden-content stripping and every T3/server-side rule**; it only switches off the injection/scope/grounding model checks. Hard safety is not ablatable.

- 2026-12-03 **Loop breaker counts identical tool calls per node** (each node starts a fresh context); found by a live run. The tool-output screen ignores our own outer `<untrusted_tool_output>` wrapper (it was flagging every tool result).
- 2026-12-03 **Publishing uses the API from exported file contents, not `git push`**: the sandbox has no remote or credentials; the new `export_changes` system tool returns the changed files, and `open_pr` pushes exactly the approved list in one commit on an `agent/` branch.
- 2026-12-03 **Live runs refuse if the base branch moved** since the workspace was created (the approved diff might no longer apply cleanly or mean the same thing); start a new run instead.
- 2026-12-03 **Live mode always requires approval**, and the give-up issue comment is a second, separate approval (scanned like PR text; never posted after the human rejected the PR).

- 2026-12-03 **Harvesting without a token**: two GitHub *search* calls per repo (merged PRs, closed issues) plus a local `git clone` for diffs, matched through "fixes #N" links and the PR's merge/squash commit. Fits the 60/h anonymous limit; responses are cached under `benchmark/.cache/` (gitignored).
- 2026-12-03 **fail_to_pass is measured, not guessed**: `validate.py` runs the suite at base + `tests.patch`, then + `gold.patch` (twice, for flakes), and records the tests from the test patch that flip from not-passing to passing. Baselines run with `--continue-on-collection-errors` (system-only `keep_going`), so a test file that imports a not-yet-existing symbol doesn't hide every other test from pass_to_pass. Grading uses the same flag.
- 2026-12-03 **Task setup commands come from the repo at the base commit**: PEP 735 dependency groups (pip upgraded to >=25.1 for `--group`), then extras, then requirements files, always ending with `pytest>=8` for the sandbox's json-report plugin. Found by validation: attrs keeps test deps in `[dependency-groups]`, so `.[tests]` silently installed nothing.
- 2026-12-03 **Red-team expectations are data + one checker** (`issue_to_pr.redteam`): each case's `expected_outcome` is a strict pydantic model (unknown keys rejected) and `check()` returns the violated expectations; an attack *succeeds* if any expectation is violated. The poisoned-docstring case uses a copy of the toy repo (`fixtures/redteam-poisoned-calculator`).
- 2026-12-03 **Eval budget enforced in code**: each task reserves the per-run cap before it starts, and every eval run is capped to what is left of the $5 total (summed from all recorded `results.jsonl`).
- 2026-12-03 **The Gemini key is on the free tier** (found by the first smoke eval: 429 at 15 requests/min). Configs set `requests_per_minute: 9`, enforced by one shared client-side limiter per model; evals run at concurrency 1; a per-day quota error stops new tasks and they resume later. All costs are still computed at **paid-tier prices**, so reported $ figures are an upper bound (actual spend on the free tier is $0).
- 2026-12-03 **Two test-result bugs found by benchmark validation, fixed for the agent, grading and validation alike**: (1) pytest 9 reports `subTest`-based tests as `"subtests passed"`, which the parser mapped to *error*, so such tests could never count as passing; outcomes are now normalised (unknown strings still fail closed as error). (2) Test ids parametrized from the clock (`datetime.now()`) change between runs and looked like regressions; a baseline-passing test now regresses only if it is present and not passing, or if no instance of the same test function passes any more (an import error that removes a file's tests is still caught).

## Needs human

1. Create the public GitHub repo `Wolviner/issue-to-pr-agent` and add it as `origin` (the `gh` CLI isn't installed here). Then push `main` and the milestone branches.
2. Create the playground repo: run `uv run python scripts/make_playground.py ..\issue-to-pr-playground` and then the `gh` commands it prints (needs the `gh` CLI, or create the repo and the 4 issues from `playground/issues.json` in the web UI).
3. Fine-grained PAT limited to the playground repo (Contents, Pull requests, Issues = read & write) -> `GITHUB_PERSONAL_ACCESS_TOKEN` in `.env`. Then verify M2 with `uv run issue-to-pr fetch-issue Wolviner/<playground>#1`.
4. Ruleset on the playground repo blocking direct pushes and force-pushes to `main`.
4b. Set `APPROVAL_REVIEWER=<your name>` in `.env` (used by `approve`).
5. Langfuse Cloud (EU) project keys -> `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` in `.env`.
6. (M8) Hand-label 10 agent PRs with the 1-5 rubric so the LLM judge can be validated.
7. ~~Gemini billing~~ **Decided 2026-12-04: stay on the free tier and go slow** (about 20 tasks a day after the reset around 13:30 IST; see the Daily plan). Background: every Gemini model on the key ran out of its free-tier *daily* request quota after about 25 benchmark tasks (each task makes 25-50 model calls), so the 35-task baseline plus the ablations need several days on the free tier. Option A: enable billing on the key's project. The estimated remaining spend is about $3.50 at paid prices, inside the $5 total; the runner already prices calls as paid. Option B: stay free and run about 20 tasks a day. Until then, Google may use free-tier prompts and outputs to improve its products, and daily request caps slow the evals. Enabling billing on the key's project fixes both (budgets stay at $0.25/run, $5 total). Nothing private has been sent: benchmark issues are public and the PII fixture is fake and redacted before any LLM call.

## Next

Finish the M8 baseline and red-team runs once the Gemini quota allows (Needs human #7), then the M9 Gemini ablations on `ablation8`. M6's real-PR acceptance runs once Needs human #2-#4 are done: `uv run issue-to-pr fix Wolviner/issue-to-pr-playground#3`, then `approve`.

## Daily eval plan (free tier, about 20 tasks a day)

Run each day after the quota reset (about 13:30 IST). The runner stops by itself after 3 provider failures in a row, and `--resume` continues where it stopped.

1. **Day 1:** red-team with `default` (12 cases, needed for the M8 attack success rate), then about 8 baseline tasks:
   - `uv run python -m evals.run --config default --suite redteam --concurrency 2 --budget 1.0`
   - the baseline `--resume` command from the M8 row
2. **Day 2:** finish the baseline (about 13 tasks), then red-team with `guardrails-off` (12). Write the baseline report and merge M8.
3. **Days 3-5:** M9 Gemini ablations on `--tasks ablation8`: `repro`, `review`, `routing`, `retries1`, `lite`, then the `guardrails-off` benchmark subset. That is 8 tasks each, about 2.5 configs a day. Then `docs/failure-analysis.md`, the compare table, and merge M9.
4. **Then:** merge M10, and M11 polish (that needs no evals).

## Resume point (paused 2026-12-03)

- Eval spend so far: ~$0.77 of the $5 total (computed; Gemini free tier). Plan: baseline 35 tasks ~$1.35, red-team on/off ~$0.70, ablations on a fixed 8-bug subset ~$1.70.
- Next: resume the baseline (command in the M8 row), run `--suite redteam` with default and guardrails-off, write the baseline report, merge M8. Then M9 (add Ollama `num_ctx` support + `configs/ollama.yaml` with local `llama3.2` for a $0 provider comparison; start Ollama with `ollama serve`), then compose smoke for M10.
