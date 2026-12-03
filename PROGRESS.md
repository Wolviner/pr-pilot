# PROGRESS

Living status for the issue-to-PR agent..

## Status

| Milestone | Status | Branch | Notes |
|---|---|---|---|
| M0 Skeleton | done | `m0-skeleton` | uv, ruff, mypy strict, pytest, pre-commit + detect-secrets, CI workflow (local checks green; CI runs once the GitHub repo exists) |
| M1 Sandbox + sandbox-mcp | done | `m1-sandbox` | Hardened image + Docker backend, FastMCP server (14 tools, 2 resources, 1 prompt), server-side policy, isolation tests, MCP Inspector CLI verified, threat model draft |
| M2 GitHub MCP client | done (live check pending PAT) | `m2-github-mcp` | Read-only + write GitHub MCP instances (v2.3.0, Docker stdio), adapters-loaded per-node tool sets, write wrapper, `fetch-issue`. Read-only mode verified against the real image; live `fetch-issue` waits for the PAT (Needs human #3) |
| M3 Minimal agent | next | | |
| M4 Full graph | | | |
| M5 Guardrail layer | | | |
| M6 Live PRs | | | |
| M7 Benchmark + red-team | | | |
| M8 Eval runner + baseline | | | |
| M9 Ablations | | | |
| M10 Service + UI | | | |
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

## Needs human

1. Create the public GitHub repo `Wolviner/issue-to-pr-agent` and add it as `origin` (the `gh` CLI isn't installed here). Then push `main` and the milestone branches.
2. Create the playground repo (default `Wolviner/issue-to-pr-playground`) - M6 provides its files and seeded issues.
3. Fine-grained PAT limited to the playground repo (Contents, Pull requests, Issues = read & write) -> `GITHUB_PERSONAL_ACCESS_TOKEN` in `.env`. Then verify M2 with `uv run issue-to-pr fetch-issue Wolviner/<playground>#1`.
4. Ruleset on the playground repo blocking direct pushes and force-pushes to `main`.
5. Langfuse Cloud (EU) project keys -> `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` in `.env`.
6. (M8) Hand-label 10 agent PRs with the 1-5 rubric so the LLM judge can be validated.

## Next

M3: minimal end-to-end agent (intake -> setup -> localize -> edit -> verify -> cleanup), LLM layer with capability check and cost tracking, basic limits, Langfuse tracing (when keys arrive).
