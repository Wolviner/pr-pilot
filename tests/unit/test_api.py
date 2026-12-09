"""M10 service guardrails: API auth, webhook signature + replay protection, trigger filtering,
allowlist, decision validation before resuming, one active task per run."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from issue_to_pr.api import (
    DeliveryStore,
    RunManager,
    create_app,
    label_trigger,
    verify_signature,
)
from issue_to_pr.approval import ApprovalDecision, ApprovalPayload, CommentPayload
from issue_to_pr.config import Settings
from tests.unit.test_approval import payload

TOKEN = "t" * 32
SECRET = "webhook-secret-for-tests-0123456789"  # pragma: allowlist secret
REPO = "wolviner/issue-to-pr-playground"


def settings(**kw: Any) -> Settings:
    base: dict[str, Any] = {
        "api_token": TOKEN,
        "github_webhook_secret": SECRET,
        "allowed_pr_repos": REPO,
    }
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[call-arg]


class Calls:
    def __init__(self, pending: list[ApprovalPayload | CommentPayload] | None = None) -> None:
        self.started: list[tuple[str, str, str, str]] = []
        self.resumed: list[tuple[str, ApprovalDecision]] = []
        self.pending = pending or []
        self.gate = asyncio.Event()
        self.block = False

    async def start(self, ref: str, config: str, base: str, run_id: str) -> None:
        self.started.append((ref, config, base, run_id))
        if self.block:
            await self.gate.wait()

    async def resume(self, run_id: str, decision: ApprovalDecision) -> None:
        self.resumed.append((run_id, decision))
        if self.block:
            await self.gate.wait()

    async def pending_fn(self) -> list[ApprovalPayload | CommentPayload]:
        return self.pending

    async def status(self, run_id: str) -> dict[str, Any] | None:
        return {"run_id": run_id, "status": "awaiting_approval"} if run_id == "r1" else None


def client(tmp_path: Path, calls: Calls, **kw: Any) -> TestClient:
    s = settings(**kw)
    mgr = RunManager(
        s,
        start_fn=calls.start,
        resume_fn=calls.resume,
        pending_fn=calls.pending_fn,
        status_fn=calls.status,
    )
    return TestClient(create_app(s, mgr, DeliveryStore(tmp_path / "d.sqlite")))


AUTH = {"Authorization": f"Bearer {TOKEN}"}


def labeled(repo: str = REPO, label: str = "agent-fix", **issue: Any) -> dict[str, Any]:
    return {
        "action": "labeled",
        "label": {"name": label},
        "issue": {"number": 3, "state": "open", **issue},
        "repository": {"full_name": repo},
        "sender": {"login": "wolviner"},
    }


def signed(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_hook(
    c: TestClient,
    data: dict[str, Any],
    *,
    delivery: str = "d-1",
    sig: str | None = None,
    event: str = "issues",
) -> Any:
    body = json.dumps(data).encode()
    return c.post(
        "/webhook/github",
        content=body,
        headers={
            "X-Hub-Signature-256": sig if sig is not None else signed(body),
            "X-GitHub-Delivery": delivery,
            "X-GitHub-Event": event,
            "Content-Type": "application/json",
        },
    )


# ----------------------------------------------------------------------------- auth
def test_app_refuses_to_start_without_a_strong_token() -> None:
    with pytest.raises(RuntimeError, match="API_TOKEN"):
        create_app(settings(api_token=None))
    with pytest.raises(RuntimeError, match="API_TOKEN"):
        create_app(settings(api_token="short"))


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/runs"), ("get", "/runs/r1"), ("post", "/runs"), ("post", "/runs/r1/decision")],
)
def test_every_run_endpoint_needs_the_bearer_token(tmp_path: Path, method: str, path: str) -> None:
    c = client(tmp_path, Calls())
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {TOKEN}"}):
        r = getattr(c, method)(path, headers=headers, **({"json": {}} if method == "post" else {}))
        assert r.status_code == 401, (path, headers)
    assert c.get("/healthz").status_code == 200


def test_api_docs_are_not_exposed(tmp_path: Path) -> None:
    c = client(tmp_path, Calls())
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 200


# ----------------------------------------------------------------------------- runs
def test_start_run_checks_the_allowlist(tmp_path: Path) -> None:
    calls = Calls()
    c = client(tmp_path, calls)
    r = c.post("/runs", json={"issue": "someone/upstream#1"}, headers=AUTH)
    assert r.status_code == 403 and "ALLOWED_PR_REPOS" in r.text
    assert c.post("/runs", json={"issue": "not a ref"}, headers=AUTH).status_code == 422
    r = c.post("/runs", json={"issue": "Wolviner/issue-to-pr-playground#3"}, headers=AUTH)
    assert r.status_code == 202 and r.json()["run_id"].startswith("issue-to-pr-playground-3-")
    assert calls.started[0][0].lower() == f"{REPO}#3"


def test_get_run_and_unknown_run(tmp_path: Path) -> None:
    c = client(tmp_path, Calls())
    assert c.get("/runs/r1", headers=AUTH).json()["status"] == "awaiting_approval"
    assert c.get("/runs/nope", headers=AUTH).status_code == 404


def test_decision_validated_before_resuming(tmp_path: Path) -> None:
    calls = Calls(pending=[payload(t1=["dependency file changed"])])
    c = client(tmp_path, calls)
    url = "/runs/r1/decision"
    # approving without ticking the T1 reason is refused here (and again inside the graph)
    r = c.post(url, json={"action": "approve", "reviewer": "milo"}, headers=AUTH)
    assert r.status_code == 422 and "T1" in r.text
    r = c.post(url, json={"action": "feedback", "reviewer": "milo"}, headers=AUTH)
    assert r.status_code == 422
    assert c.post(url, json={"action": "approve", "reviewer": ""}, headers=AUTH).status_code == 422
    assert not calls.resumed
    ok = {"action": "approve", "reviewer": "milo", "t1_ticks": ["dependency file changed"]}
    assert c.post(url, json=ok, headers=AUTH).status_code == 202
    assert calls.resumed[0][1].reviewer == "milo"
    assert c.post("/runs/other/decision", json=ok, headers=AUTH).status_code == 404


def test_expired_approval_can_only_be_rejected(tmp_path: Path) -> None:
    calls = Calls(pending=[payload(expires_in_h=-1)])
    c = client(tmp_path, calls)
    url = "/runs/r1/decision"
    r = c.post(url, json={"action": "approve", "reviewer": "milo"}, headers=AUTH)
    assert r.status_code == 422 and "expired" in r.text
    assert (
        c.post(url, json={"action": "reject", "reviewer": "milo"}, headers=AUTH).status_code == 202
    )


async def test_one_active_task_per_run_and_per_issue() -> None:
    calls = Calls(pending=[payload()])
    calls.block = True
    mgr = RunManager(
        settings(), start_fn=calls.start, resume_fn=calls.resume, pending_fn=calls.pending_fn
    )
    mgr.start(f"{REPO}#3")
    await asyncio.sleep(0)
    with pytest.raises(Exception, match="already working"):
        mgr.start(f"{REPO}#3")
    d = ApprovalDecision(action="reject", reviewer="milo")
    await mgr.decide("r1", d)
    await asyncio.sleep(0)
    with pytest.raises(Exception, match="already being resumed"):
        await mgr.decide("r1", d)
    calls.gate.set()
    await asyncio.gather(*mgr.tasks.values())
    assert not mgr.active_issue  # finished runs free the issue
    mgr.start(f"{REPO}#3")


async def test_background_failures_are_recorded() -> None:
    async def boom(*_: Any) -> None:
        raise RuntimeError("sandbox down")

    async def status(run_id: str) -> dict[str, Any] | None:
        return None

    mgr = RunManager(settings(), start_fn=boom, status_fn=status)
    run_id = mgr.start(f"{REPO}#4")
    await asyncio.gather(*mgr.tasks.values())
    out = await mgr.status(run_id)
    assert out is not None and "sandbox down" in out["error"]


# ----------------------------------------------------------------------------- webhook
def test_signature_helper() -> None:
    body = b'{"a":1}'
    assert verify_signature(SECRET, body, signed(body))
    assert not verify_signature(SECRET, body, signed(body, "other-secret"))
    assert not verify_signature(SECRET, body + b" ", signed(body))
    assert not verify_signature(SECRET, body, None)
    assert not verify_signature(SECRET, body, "sha1=" + signed(body)[7:])


def test_unsigned_or_badly_signed_webhooks_are_rejected(tmp_path: Path) -> None:
    calls = Calls()
    c = client(tmp_path, calls)
    assert post_hook(c, labeled(), sig="").status_code == 401
    assert post_hook(c, labeled(), sig=signed(b"something else")).status_code == 401
    body = json.dumps(labeled()).encode()
    r = c.post(
        "/webhook/github",
        content=body,
        headers={"X-GitHub-Delivery": "x", "X-GitHub-Event": "issues"},
    )
    assert r.status_code == 401
    assert not calls.started


def test_webhook_refused_when_no_secret_configured(tmp_path: Path) -> None:
    c = client(tmp_path, Calls(), github_webhook_secret=None)
    assert post_hook(c, labeled()).status_code == 503


def test_signed_label_event_starts_one_run_and_replays_are_ignored(tmp_path: Path) -> None:
    calls = Calls()
    c = client(tmp_path, calls)
    r = post_hook(c, labeled(), delivery="abc")
    assert r.status_code == 202 and r.json()["status"] == "started"
    replay = post_hook(c, labeled(), delivery="abc")
    assert replay.status_code == 200 and "duplicate" in replay.json()["status"]
    assert len(calls.started) == 1
    # replay protection is persisted (survives an API restart)
    c2 = client(tmp_path, calls)
    assert "duplicate" in post_hook(c2, labeled(), delivery="abc").json()["status"]
    assert len(calls.started) == 1


def test_oversized_webhook_rejected(tmp_path: Path) -> None:
    c = client(tmp_path, Calls())
    big = labeled(body="x" * 1_100_000)
    assert post_hook(c, big).status_code == 413


@pytest.mark.parametrize(
    ("data", "event", "reason"),
    [
        (labeled(label="bug"), "issues", "label"),
        ({**labeled(), "action": "opened"}, "issues", "labeled"),
        (labeled(), "issue_comment", "labeled"),
        (labeled(repo="someone/upstream"), "issues", "ALLOWED_PR_REPOS"),
        (labeled(pull_request={"url": "x"}), "issues", "pull requests"),
        (labeled(state="closed"), "issues", "closed"),
    ],
)
def test_only_the_trigger_label_on_allowed_repos_starts_runs(
    tmp_path: Path, data: dict[str, Any], event: str, reason: str
) -> None:
    calls = Calls()
    c = client(tmp_path, calls)
    r = post_hook(c, data, event=event, delivery=f"d-{reason}")
    assert r.status_code == 202 and reason in r.json()["status"]
    assert not calls.started


def test_sender_allowlist() -> None:
    s = settings(webhook_allowed_senders="alice,Bob")
    assert label_trigger("issues", labeled(), s)[0] is None  # sender wolviner not listed
    data = {**labeled(), "sender": {"login": "bob"}}
    assert label_trigger("issues", data, s)[0] == f"{REPO}#3"


def test_ping_is_answered_after_verification(tmp_path: Path) -> None:
    c = client(tmp_path, Calls())
    assert post_hook(c, {"zen": "hi"}, event="ping", delivery="p1").json()["status"] == "pong"
    assert post_hook(c, {"zen": "hi"}, event="ping", delivery="p2", sig="").status_code == 401
