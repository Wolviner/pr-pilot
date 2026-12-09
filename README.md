# issue-to-pr-agent

A LangGraph agent that takes a GitHub issue, explores the repository, writes a fix, proves it
with tests in a locked-down Docker sandbox, passes policy and safety checks, gets **human
approval**, and opens a pull request.

> Work in progress. See [PROGRESS.md](PROGRESS.md) for status.

## Quick start (Windows / PowerShell)

```powershell
uv sync
Copy-Item .env.example .env   # then fill in keys
uv run issue-to-pr check-config
uv run pytest
```

## Live PRs (playground repo only)

Live mode fixes a real GitHub issue and opens a PR, but **only** on repos listed in
`ALLOWED_PR_REPOS`, and only after a human approves the exact diff. Eval runs never touch GitHub.

1. **Playground repo.** `uv run python scripts/make_playground.py ..\issue-to-pr-playground`
   builds it locally (toy package plus 4 seeded bug reports) and prints the `gh` commands that
   publish it. See [playground/README.md](playground/README.md).
2. **Fine-grained PAT** (GitHub, Settings, Developer settings, Fine-grained tokens):
   - Repository access: *Only select repositories*, the playground repo only.
   - Permissions: **Contents** read & write, **Pull requests** read & write, **Issues** read & write
     (Metadata read-only is added automatically). Nothing else.
   - Short expiry (for example 30 days). Put it in `.env` as `GITHUB_PERSONAL_ACCESS_TOKEN`.
     It is passed only to the GitHub MCP containers, never to the sandbox or an LLM.
3. **Ruleset on `main`** (repo Settings, Rules, Rulesets, New branch ruleset): target the default
   branch, enable *Restrict deletions*, *Block force pushes* and *Require a pull request before
   merging*, with no bypass list. Then even a bug in this project cannot push to `main`.
4. Set `ALLOWED_PR_REPOS=Wolviner/issue-to-pr-playground` and `APPROVAL_REVIEWER=<your name>`
   in `.env`, then run `uv run issue-to-pr check-config`.

```powershell
uv run issue-to-pr fix Wolviner/issue-to-pr-playground#3   # runs, then pauses for approval
uv run issue-to-pr runs                                    # what is waiting
uv run issue-to-pr approve <run_id> [--tick REASON]        # or --reject / --feedback TEXT
```

What the code enforces (not the prompt): the issue comes from a **read-only** GitHub MCP instance;
the write instance is opened only inside `open_pr` and the approved give-up comment. Before any
write, `open_pr` re-checks that the approval has not expired, that the workspace diff still
matches the approved SHA-256, that the base branch has not moved, that the exported files are
exactly the approved list (no deletions), and the writer re-checks the repo allowlist, the
`agent/` branch prefix and the protected paths. If the agent gives up, the explanatory issue
comment is a separate approval (and is skipped entirely if you rejected the PR).

## Service: API, approval UI, webhook (docker compose)

`docker compose up` runs four containers: **api** (FastAPI, the orchestrator), **ui** (Gradio
approval page), **postgres** (LangGraph checkpoints, so paused runs survive restarts) and
**sandbox-mcp** (the same hardened sandbox server, over streamable HTTP). Only the api holds the
LLM, GitHub and Langfuse keys. sandbox-mcp holds the Docker socket and nothing else. The ui only
knows the API URL and token. Ports bind to `127.0.0.1`.

1. In `.env`, set `API_TOKEN`, `UI_USERNAME`, `UI_PASSWORD`, `POSTGRES_PASSWORD`,
   `SANDBOX_MCP_TOKEN`, `SANDBOX_MCP_SYSTEM_TOKEN` and `GITHUB_WEBHOOK_SECRET`. Generate each one
   with `uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`. The containers
   refuse to start with a missing or short value.
2. `docker compose build`, then `docker compose up -d`. This builds the sandbox image too.
   Check the stack with `uv run python scripts/compose_smoke.py --sandbox`. It runs 12 checks:
   health, auth on every route, UI login, sandbox-mcp not exposed and holding no other secrets,
   and a real sandbox created through it.
3. Open <http://127.0.0.1:7860> and log in. Pending runs show all seven approval sections. Tick
   every T1 reason, then Approve, Reject, or Send feedback. The reviewer recorded is the
   logged-in user.

API (bearer token on every call):

```powershell
$h = @{ Authorization = "Bearer $env:API_TOKEN" }
Invoke-RestMethod -Method Post http://127.0.0.1:8000/runs -Headers $h -ContentType application/json `
  -Body '{"issue": "Wolviner/issue-to-pr-playground#3"}'
Invoke-RestMethod http://127.0.0.1:8000/runs -Headers $h            # pending approvals
Invoke-RestMethod http://127.0.0.1:8000/runs/<run_id> -Headers $h   # status, PR link
```

**GitHub webhook (label an issue `agent-fix` to start a run).** The API listens on localhost,
so GitHub reaches it through a tunnel, for example
[cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/):

```powershell
cloudflared tunnel --url http://127.0.0.1:8000   # prints https://<random>.trycloudflare.com
```

In the playground repo, go to Settings, Webhooks, Add webhook:
- Payload URL: `https://<tunnel-host>/webhook/github`
- Content type: `application/json`
- Secret: the value of `GITHUB_WEBHOOK_SECRET`
- Events: *Let me select individual events*, then **Issues** only

Every delivery's `X-Hub-Signature-256` is verified before the body is read as JSON. Unsigned or
wrongly signed calls get 401. A replayed delivery id is ignored, even after a restart. Only the
`agent-fix` label on an `ALLOWED_PR_REPOS` repo starts a run, optionally limited to
`WEBHOOK_ALLOWED_SENDERS`. A run started this way still pauses for your approval in the UI.
Stop the tunnel when you are done.

Local development without Docker: `uv run uvicorn issue_to_pr.api:app` and
`uv run python -m issue_to_pr.ui` (SQLite checkpoints, stdio sandbox-mcp). Postgres checkpoints
need Linux, or another non-Windows event loop, because psycopg's async driver does not run on
the Windows default loop.
