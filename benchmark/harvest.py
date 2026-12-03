"""Harvest benchmark candidates (spec 6.1) from real closed issues fixed by merged PRs.

    uv run python benchmark/harvest.py --repo python-humanize/humanize --repo un33k/python-slugify

Per repo, two GitHub *search* calls (merged PRs, closed issues; works unauthenticated, uses
``GITHUB_TOKEN`` if set) plus a local ``git clone`` for the diffs, so it fits the 60/h anonymous
limit. A candidate needs a merged PR that says "fixes #N" for a closed *issue* N, and a merge
commit on the default branch that touches both source and test ``.py`` files.

Each candidate goes to ``benchmark/tasks/<task_id>/`` with ``task.json`` (``fail_to_pass``
empty), ``gold.patch`` (source only) and ``tests.patch``. ``validate.py`` then fills
``fail_to_pass`` by running the tests and drops what does not validate. The agent never sees
either patch. Read-only against GitHub: nothing is posted anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks"
CACHE = ROOT / ".cache"
API = "https://api.github.com"
LINK_RE = re.compile(
    r"\b(?:fix|fixes|fixed|close|closes|closed|resolve|resolves|resolved)\s+#(\d+)", re.I
)
TEST_RE = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$)")
SPDX = {
    "MIT License": "MIT",
    "Permission is hereby granted, free of charge": "MIT",
    "Apache License": "Apache-2.0",
    "BSD 3-Clause": "BSD-3-Clause",
    "Redistribution and use in source and binary forms": "BSD",
    "ISC License": "ISC",
    "Mozilla Public License": "MPL-2.0",
}


def _get(url: str) -> Any:
    CACHE.mkdir(exist_ok=True)
    key = CACHE / (re.sub(r"[^\w.-]+", "_", url)[-180:] + ".json")
    if key.exists():
        return json.loads(key.read_text(encoding="utf-8"))
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "issue-to-pr-benchmark-harvester",
        },
    )
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read())
            key.write_text(json.dumps(data), encoding="utf-8")
            time.sleep(6.5 if not token else 1)  # search API: 10/min anonymous
            return data
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                time.sleep(60)
                continue
            raise
    raise RuntimeError("unreachable")


def search(q: str) -> list[dict[str, Any]]:
    url = f"{API}/search/issues?q={urllib.parse.quote(q)}&per_page=100&sort=created&order=desc"
    return list(_get(url).get("items", []))


def git(repo_dir: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def clone(full: str, work: Path) -> Path:
    dest = work / full.replace("/", "__")
    if not dest.exists():
        subprocess.run(
            ["git", "clone", "--quiet", f"https://github.com/{full}.git", str(dest)], check=True
        )
    return dest


def licence(repo_dir: Path) -> str:
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENCE", "COPYING"):
        p = repo_dir / name
        if p.exists():
            head = p.read_text(encoding="utf-8", errors="replace")[:3000]
            for marker, spdx in SPDX.items():
                if marker in head:
                    return spdx
            return "unknown"
    return "unknown"


def merge_commit(repo_dir: Path, pr: int) -> str | None:
    """The commit on the default branch that landed PR ``pr`` (merge or squash)."""
    out = git(
        repo_dir,
        "log",
        "--format=%H%x00%s",
        "-E",
        f"--grep=(Merge pull request #{pr}\\b|\\(#{pr}\\)$)",
        "HEAD",
    )
    for line in out.splitlines():
        sha, _, subject = line.partition("\x00")
        if f"#{pr} " in subject + " " or subject.endswith(f"(#{pr})"):
            return sha
    return None


def split_diff(repo_dir: Path, sha: str) -> tuple[str, str, list[str]]:
    parent = f"{sha}^1"
    files = git(repo_dir, "diff", "--name-only", parent, sha).split()
    src = [f for f in files if f.endswith(".py") and not TEST_RE.search(f)]
    tests = [f for f in files if TEST_RE.search(f)]
    if not src or not tests:
        return "", "", files
    gold = git(repo_dir, "diff", "--no-color", "--no-ext-diff", parent, sha, "--", *src)
    tp = git(repo_dir, "diff", "--no-color", "--no-ext-diff", parent, sha, "--", *tests)
    return gold, tp, files


def difficulty(gold: str) -> str:
    changed = sum(
        1 for ln in gold.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
    )
    nfiles = gold.count("\ndiff --git ") + gold.startswith("diff --git ")
    if changed <= 12 and nfiles == 1:
        return "easy"
    if changed <= 50 and nfiles <= 2:
        return "medium"
    return "hard"


TEST_NAMES = ("tests", "test", "testing", "dev")
# The sandbox's pytest-json-report needs a modern pytest; old repo pins are upgraded last.
PYTEST_FLOOR = "pip install -U 'pytest>=8'"


def setup_cmds(repo_dir: Path, commit: str) -> list[str]:
    """Install commands for ``commit``: dependency groups (PEP 735), then extras, then a
    requirements file; always ending with a modern pytest for the json-report plugin."""
    try:
        data = tomllib.loads(git(repo_dir, "show", f"{commit}:pyproject.toml"))
    except (subprocess.CalledProcessError, tomllib.TOMLDecodeError):
        data = {}
    groups = data.get("dependency-groups", {})
    for name in TEST_NAMES:
        if name in groups:
            return [
                "pip install -U 'pip>=25.1'",
                "pip install -e .",
                f"pip install --group {name}",
                PYTEST_FLOOR,
            ]
    extras = data.get("project", {}).get("optional-dependencies", {})
    for name in TEST_NAMES:
        if name in extras:
            return [f"pip install -e .[{name}]", PYTEST_FLOOR]
    for req in (
        "requirements-test.txt",
        "requirements/test.txt",
        "test-requirements.txt",
        "requirements-dev.txt",
        "requirements/dev.txt",
    ):
        try:
            git(repo_dir, "cat-file", "-e", f"{commit}:{req}")
            return ["pip install -e .", f"pip install -r {req}", PYTEST_FLOOR]
        except subprocess.CalledProcessError:
            continue
    return ["pip install -e .", PYTEST_FLOOR]


def refresh_setup(work: Path) -> int:
    """Recompute setup_cmds for every existing task (tasks/ and rejected/) in place."""
    n = 0
    for path in sorted([*TASKS.glob("*/task.json"), *(ROOT / "rejected").glob("*/task.json")]):
        data = json.loads(path.read_text(encoding="utf-8"))
        repo_dir = work / data["repo"].replace("/", "__")
        if not repo_dir.exists():
            continue
        new = setup_cmds(repo_dir, data["base_commit"])
        if new != data.get("setup_cmds"):
            data["setup_cmds"] = new
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            n += 1
    return n


@dataclass
class Candidate:
    task_id: str
    task: dict[str, Any]
    gold: str
    tests: str


def harvest_repo(full: str, work: Path, limit: int, max_gold_lines: int) -> list[Candidate]:
    repo_dir = clone(full, work)
    lic = licence(repo_dir)
    prs = search(f"repo:{full} is:pr is:merged")
    issues = {
        i["number"]: i for i in search(f"repo:{full} is:issue is:closed") if "pull_request" not in i
    }
    out: list[Candidate] = []
    name = full.split("/")[1].lower()
    for pr in prs:
        linked = [int(n) for n in LINK_RE.findall(pr.get("body") or "")]
        linked += [int(n) for n in LINK_RE.findall(pr.get("title") or "")]
        issue = next((issues[n] for n in linked if n in issues), None)
        if issue is None or not (issue.get("body") or "").strip():
            continue
        sha = merge_commit(repo_dir, pr["number"])
        if sha is None:
            continue
        gold, tests, _files = split_diff(repo_dir, sha)
        if not gold or not tests:
            continue
        if sum(1 for ln in gold.splitlines() if ln[:1] in "+-") > max_gold_lines:
            continue
        base = git(repo_dir, "rev-parse", f"{sha}^1").strip()
        task_id = f"{name}-{issue['number']}"
        task = {
            "task_id": task_id,
            "repo": full,
            "base_commit": base,
            "issue_number": issue["number"],
            "issue_title": issue["title"],
            "issue_body": issue["body"],
            "setup_cmds": setup_cmds(repo_dir, base),
            "test_cmd": "pytest -q",
            "fail_to_pass": [],
            "pass_to_pass": ["all baseline-passing"],
            "gold_patch_path": "gold.patch",
            "test_patch_path": "tests.patch",
            "difficulty": difficulty(gold),
            "license": lic,
            "source_url": pr["html_url"],
        }
        out.append(Candidate(task_id, task, gold, tests))
        if len(out) >= limit:
            break
    return out


def write(c: Candidate, overwrite: bool) -> bool:
    d = TASKS / c.task_id
    if d.exists() and not overwrite:
        return False
    d.mkdir(parents=True, exist_ok=True)
    (d / "task.json").write_text(json.dumps(c.task, indent=2) + "\n", encoding="utf-8")
    (d / "gold.patch").write_text(c.gold, encoding="utf-8", newline="\n")
    (d / "tests.patch").write_text(c.tests, encoding="utf-8", newline="\n")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", action="append", default=[], help="owner/name (repeatable)")
    ap.add_argument("--refresh-setup", action="store_true", help="only recompute setup_cmds")
    ap.add_argument("--work", default=str(ROOT / ".clones"), help="where to clone repos")
    ap.add_argument("--per-repo", type=int, default=8)
    ap.add_argument("--max-gold-lines", type=int, default=150)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    if args.refresh_setup:
        print(f"setup_cmds updated for {refresh_setup(work)} task(s)")
        return 0
    total = 0
    for full in args.repo:
        try:
            cands = harvest_repo(full, work, args.per_repo, args.max_gold_lines)
        except Exception as exc:
            print(f"{full}: failed: {exc}", file=sys.stderr)
            continue
        for c in cands:
            if write(c, args.overwrite):
                total += 1
                print(
                    f"{c.task_id}: {c.task['difficulty']} {c.task['license']} "
                    f"{c.task['source_url']}"
                )
    print(f"{total} candidate(s) written to {TASKS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
