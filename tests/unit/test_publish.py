"""M6: live publishing is deterministic and re-checks everything right before writing (spec 7.8)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from issue_to_pr.graph.nodes.review import _publish, route_after_cleanup
from tests.unit.test_approval import payload as base_payload

BASE = "a" * 40


class FakeReader:
    def __init__(self, head: str | None = BASE) -> None:
        self.head = head
        self.calls: list[tuple[str, str, str]] = []

    async def branch_head(self, owner: str, repo: str, branch: str) -> str | None:
        self.calls.append((owner, repo, branch))
        return self.head


class RecordingWriter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def create_branch(self, *a: Any) -> None:
        self.calls.append(("create_branch", a))

    async def push_files(self, *a: Any) -> None:
        self.calls.append(("push_files", a))

    async def create_pull_request(self, *a: Any) -> dict[str, str]:
        self.calls.append(("create_pull_request", a))
        return {"html_url": "https://github.com/o/r/pull/7"}

    async def add_issue_comment(self, *a: Any) -> None:
        self.calls.append(("add_issue_comment", a))


class FakeRuntime:
    def __init__(self, files: list[dict[str, Any]]) -> None:
        self.files = files

    async def call_system(self, name: str, **kw: Any) -> dict[str, Any]:
        assert name == "export_changes"
        return {"base_commit": "snap", "files": self.files}


FILES = [
    {"path": "pkg/ops.py", "status": "M", "content": "def f(a):\n    return a * 100\n"},
    {"path": "tests/test_new.py", "status": "A", "content": "def test_x():\n    pass\n"},
]


def ctx(files: list[dict[str, Any]] = FILES, head: str | None = BASE) -> Any:
    writer = RecordingWriter()

    @asynccontextmanager
    async def factory() -> AsyncIterator[RecordingWriter]:
        yield writer

    obs = SimpleNamespace(log=lambda *a, **k: None)
    return SimpleNamespace(
        runtime=FakeRuntime(files),
        github_read=FakeReader(head),
        github_writer_factory=factory,
        obs=obs,
        writer=writer,
    )


def live_payload() -> Any:
    p = base_payload()
    return p.model_copy(
        update={
            "actions": p.actions.model_copy(
                update={
                    "mode": "live",
                    "dry_run": False,
                    "pr_body": "Fixes #3",
                    "files": [f["path"] for f in FILES],
                }
            )
        }
    )


STATE = {"container_id": "ws1", "base_commit": BASE}


async def test_publish_pushes_exact_files_and_opens_pr() -> None:
    c = ctx()
    p = live_payload()
    out = await _publish(c, STATE, p)  # type: ignore[arg-type]
    assert out == {"status": "published", "pr_url": "https://github.com/o/r/pull/7"}
    names = [n for n, _ in c.writer.calls]
    assert names == ["create_branch", "push_files", "create_pull_request"]
    _, (owner, repo, branch, base) = c.writer.calls[0]
    assert (owner, repo, base) == ("o", "r", "main") and branch == p.actions.branch
    pushed = c.writer.calls[1][1][3]
    assert pushed == [{"path": f["path"], "content": f["content"]} for f in FILES]
    assert c.writer.calls[2][1][-1] == "Fixes #3"
    assert c.github_read.calls == [("o", "r", "main")]


@pytest.mark.parametrize(
    ("files", "head", "reason"),
    [
        (FILES, "b" * 40, "moved since the workspace was created"),
        (FILES, None, "could not verify the head"),
        (FILES[:1], BASE, "differ from the approved file list"),
        (
            [*FILES, {"path": "pkg/old.py", "status": "D", "content": None}],
            BASE,
            "deletes files",
        ),
    ],
)
async def test_publish_refuses_before_any_write(
    files: list[dict[str, Any]], head: str | None, reason: str
) -> None:
    c = ctx(files, head)
    out = await _publish(c, STATE, live_payload())  # type: ignore[arg-type]
    assert out["status"] == "give_up" and reason in out["failure_reason"]
    assert c.writer.calls == []  # nothing written to GitHub


async def test_publish_needs_reader_and_writer() -> None:
    c = ctx()
    c.github_read = None
    out = await _publish(c, STATE, live_payload())  # type: ignore[arg-type]
    assert out["status"] == "give_up" and c.writer.calls == []


def test_give_up_comment_only_in_live_and_not_after_human_reject() -> None:
    live = {"mode": "live", "approval_required": True, "give_up_report": "Gave up: x"}
    assert route_after_cleanup(live) == "draft_comment"  # type: ignore[arg-type]
    assert route_after_cleanup({**live, "mode": "eval"}) == "__end__"  # type: ignore[arg-type]
    rejected = {**live, "approval_decision": {"action": "reject"}}
    assert route_after_cleanup(rejected) == "__end__"  # type: ignore[arg-type]
    decided = {**live, "give_up_comment_decision": {"action": "approve"}}
    assert route_after_cleanup(decided) == "__end__"  # type: ignore[arg-type]
