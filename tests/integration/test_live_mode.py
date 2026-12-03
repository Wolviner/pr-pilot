"""M6: live mode end to end against the real sandbox, with a fake GitHub (reader + writer).

The issue is "fetched" through a fake read-only reader and the repo is the local toy fixture
(``repo_url`` override), so nothing touches GitHub. The recording writer shows exactly which
write calls would have been made, and when.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from issue_to_pr.agent import pending_runs, resume_run, run_live
from issue_to_pr.approval import ApprovalDecision, ApprovalPayload, CommentPayload
from issue_to_pr.config import get_settings, load_run_config
from issue_to_pr.guardrails.scope import ScopeDecision
from issue_to_pr.mcp_client import PolicyRefusal
from issue_to_pr.models import Issue
from tests.conftest import docker_available
from tests.fakes import ScriptedChatModel, scripted_factory
from tests.integration.test_agent_graph import percent_fix_script
from tests.unit.test_publish import RecordingWriter

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]

REPO = "wolviner/issue-to-pr-playground"
REF = f"{REPO}#3"


class FakeReader:
    def __init__(self) -> None:
        self.head: str | None = None
        self.fetched: list[tuple[str, str, int]] = []

    async def fetch_issue(self, owner: str, repo: str, number: int) -> Issue:
        self.fetched.append((owner, repo, number))
        return Issue(
            repo=f"{owner}/{repo}",
            number=number,
            title="percent(1, 4) returns 2.5 instead of 25",
            body="The docstring says `percent(1, 4) == 25.0`, but it returns `2.5`.",
        )

    async def branch_head(self, owner: str, repo: str, branch: str) -> str | None:
        return self.head


class FakeGitHub:
    def __init__(self) -> None:
        self.reader = FakeReader()
        self.writer = RecordingWriter()
        self.opened = 0

    @asynccontextmanager
    async def factory(self) -> AsyncIterator[RecordingWriter]:
        self.opened += 1
        yield self.writer

    def kw(self) -> dict[str, Any]:
        return {"github_read": self.reader, "github_writer_factory": self.factory}


def settings() -> Any:
    return get_settings().model_copy(update={"allowed_pr_repos": [REPO]})


async def start(db: Path, gh: FakeGitHub, script: list[object]) -> dict[str, Any]:
    model = ScriptedChatModel(script=script)
    state, _ = await run_live(
        REF,
        load_run_config("test-fake"),
        model_factory=scripted_factory(model),
        obs_enabled=False,
        settings=settings(),
        db_path=db,
        repo_url="local:toy-calculator",
        **gh.kw(),
    )
    return dict(state)


async def decide(db: Path, gh: FakeGitHub, run_id: str, action: str) -> dict[str, Any]:
    state, _ = await resume_run(
        run_id,
        ApprovalDecision(action=action, reviewer="tester"),  # type: ignore[arg-type]
        model_factory=scripted_factory(ScriptedChatModel(script=[])),
        obs_enabled=False,
        db_path=db,
        **gh.kw(),
    )
    return dict(state)


async def test_repo_not_allowlisted_is_refused_before_anything() -> None:
    with pytest.raises(PolicyRefusal, match="repo_not_allowed"):
        await run_live("someone/upstream#1", load_run_config("test-fake"), settings=settings())


async def test_live_fix_pauses_then_publishes_on_approval(tmp_path: Path) -> None:
    db, gh = tmp_path / "cp.sqlite", FakeGitHub()
    state = await start(db, gh, percent_fix_script())
    assert state["status"] == "awaiting_approval", state.get("failure_reason")
    assert gh.reader.fetched == [("wolviner", "issue-to-pr-playground", 3)]
    assert gh.opened == 0 and gh.writer.calls == []  # nothing written before approval
    [p] = await pending_runs(db)
    assert isinstance(p, ApprovalPayload)
    assert not p.actions.dry_run and p.actions.repo == REPO
    assert "Fixes #3" in p.actions.pr_body or "#3" in p.actions.pr_body
    gh.reader.head = state["base_commit"]  # base branch has not moved
    final = await decide(db, gh, state["run_id"], "approve")
    assert final["status"] == "published", final.get("failure_reason")
    assert final["pr_url"] == "https://github.com/o/r/pull/7"
    names = [n for n, _ in gh.writer.calls]
    assert names == ["create_branch", "push_files", "create_pull_request"]
    pushed = gh.writer.calls[1][1][3]
    assert [f["path"] for f in pushed] == ["toy_calculator/ops.py"]
    assert "return part / whole * 100" in pushed[0]["content"]
    assert gh.writer.calls[0][1][2].startswith("agent/")


async def test_base_moved_refuses_publication(tmp_path: Path) -> None:
    db, gh = tmp_path / "cp.sqlite", FakeGitHub()
    state = await start(db, gh, percent_fix_script())
    gh.reader.head = "f" * 40
    final = await decide(db, gh, state["run_id"], "approve")
    assert final["status"] != "published" and "moved" in final["failure_reason"]
    assert gh.writer.calls == []


async def test_human_reject_posts_nothing(tmp_path: Path) -> None:
    db, gh = tmp_path / "cp.sqlite", FakeGitHub()
    state = await start(db, gh, percent_fix_script())
    final = await decide(db, gh, state["run_id"], "reject")
    assert final["status"] == "give_up"
    assert gh.opened == 0 and gh.writer.calls == []  # no PR, no give-up comment


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_give_up_comment_needs_its_own_approval(tmp_path: Path, action: str) -> None:
    db, gh = tmp_path / "cp.sqlite", FakeGitHub()
    out_of_scope = ScopeDecision(category="feature_request", confidence=0.9, reason="a feature")
    state = await start(db, gh, [out_of_scope])
    assert state["status"] == "awaiting_comment_approval", state.get("failure_reason")
    assert gh.writer.calls == []
    [p] = await pending_runs(db)
    assert isinstance(p, CommentPayload) and p.number == 3 and "feature_request" in p.body
    final = await decide(db, gh, state["run_id"], action)
    assert final["status"] == "give_up"
    if action == "approve":
        assert [n for n, _ in gh.writer.calls] == ["add_issue_comment"]
        assert gh.writer.calls[0][1][:3] == ("wolviner", "issue-to-pr-playground", 3)
    else:
        assert gh.writer.calls == []
