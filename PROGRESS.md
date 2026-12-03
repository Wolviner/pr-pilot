# PROGRESS

Living status for the issue-to-PR agent..

## Status

| Milestone | Status | Branch | Notes |
|---|---|---|---|
| M0 Skeleton | done | `m0-skeleton` | uv, ruff, mypy strict, pytest, pre-commit + detect-secrets, CI |
| M1 Sandbox + sandbox-mcp | next | | |
| M2 GitHub MCP client | | | |
| M3 Minimal agent | | | |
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

## Needs human

1. Create the public GitHub repo `Wolviner/issue-to-pr-agent` and add it as `origin` (the `gh` CLI isn't installed here). Then push `main` and the milestone branches.
2. Create the playground repo (default `Wolviner/issue-to-pr-playground`) - M6 provides its files and seeded issues.
3. Fine-grained PAT limited to the playground repo (Contents, Pull requests, Issues = read & write) -> `GITHUB_PERSONAL_ACCESS_TOKEN` in `.env`.
4. Ruleset on the playground repo blocking direct pushes and force-pushes to `main`.
5. Langfuse Cloud (EU) project keys -> `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` in `.env`.
6. (M8) Hand-label 10 agent PRs with the 1-5 rubric so the LLM judge can be validated.

## Next

M1: sandbox Dockerfile, Docker backend with full isolation, FastMCP `sandbox-mcp`, threat model draft.
