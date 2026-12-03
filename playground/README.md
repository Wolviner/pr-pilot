# Playground repo

Live PRs only ever go to a repo you own that is listed in `ALLOWED_PR_REPOS`. This folder holds
the seed for that repo: the toy calculator package (from `fixtures/toy-calculator`) plus four
bug reports in [issues.json](issues.json).

```powershell
uv run python scripts/make_playground.py ..\issue-to-pr-playground
```

The script builds the repo locally and prints the `gh` commands that create the GitHub repo and
the issues. It runs none of them itself. Then follow "Live PRs" in the main README for the PAT
and the ruleset.
