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
