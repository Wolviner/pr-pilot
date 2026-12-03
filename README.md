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
