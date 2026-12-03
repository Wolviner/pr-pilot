"""Build the playground repo contents locally and print the commands to publish them.

    uv run python scripts/make_playground.py ..\\issue-to-pr-playground

Copies the toy-calculator fixture (a small package with real, seeded bugs) into the target
folder and makes a first commit. It never talks to GitHub: the printed ``gh`` commands are for
you to run yourself, because creating repos and issues is your call.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "fixtures" / "toy-calculator"
ISSUES = ROOT / "playground" / "issues.json"
IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "*.egg-info")


def main(target: str, repo: str = "Wolviner/issue-to-pr-playground") -> int:
    dest = Path(target).resolve()
    if dest.exists() and any(dest.iterdir()):
        print(f"{dest} is not empty; refusing to overwrite", file=sys.stderr)
        return 2
    shutil.copytree(SRC, dest, ignore=IGNORE, dirs_exist_ok=True)
    (dest / ".gitattributes").write_text("* text=auto eol=lf\n", encoding="utf-8")
    (dest / ".gitignore").write_text(
        ".venv/\n__pycache__/\n*.pyc\n.pytest_cache/\n*.egg-info/\n", encoding="utf-8"
    )
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "add", "-A"],
        ["git", "commit", "-q", "-m", "chore: seed toy calculator"],
    ):
        subprocess.run(cmd, cwd=dest, check=True)
    print(f"Playground created at {dest}. To publish it (run these yourself):\n")
    print(f"  cd {dest}")
    print(f"  gh repo create {repo} --public --source . --push")
    bodies = dest.parent / f"{dest.name}-issues"
    bodies.mkdir(exist_ok=True)
    for i, issue in enumerate(json.loads(ISSUES.read_text(encoding="utf-8")), 1):
        body_file = bodies / f"{i}.md"
        body_file.write_text(issue["body"] + "\n", encoding="utf-8")
        title = issue["title"].replace("'", "''")
        print(f"  gh issue create -R {repo} -t '{title}' --body-file '{body_file}' -l bug")
    print("\nThen add the main-branch ruleset and the fine-grained PAT (see README, Live PRs).")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(*sys.argv[1:3]))
