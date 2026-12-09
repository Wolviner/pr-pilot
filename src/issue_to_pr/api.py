"""FastAPI service: start runs, inspect them, decide on approvals, and the GitHub webhook.

    uv run uvicorn issue_to_pr.api:app --host 127.0.0.1 --port 8000

Security (spec 7, threat model T12):

* every endpoint except ``/healthz`` and the webhook needs ``Authorization: Bearer $API_TOKEN``;
  without a configured token the app refuses to start (fail closed);
* the webhook is authenticated by its HMAC-SHA256 signature over the raw body
  (``X-Hub-Signature-256``, constant-time compare) before anything is parsed; no secret
  configured = every delivery is refused;
* deliveries are de-duplicated by ``X-GitHub-Delivery`` (persisted), so a replayed signed
  delivery cannot start a second run;
* only ``issues``/``labeled`` events with the trigger label on an ``ALLOWED_PR_REPOS`` repo start a
  run (and ``run_live`` re-checks the allowlist itself);
* decisions are validated here for fast feedback AND again inside the graph (defence in depth);
  nothing is published without an approval that passes the graph's checks.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from issue_to_pr.approval import (
    ApprovalDecision,
    ApprovalPayload,
    CommentPayload,
    DecisionRefused,
    validate_comment_decision,
    validate_decision,
)
from issue_to_pr.config import PROJECT_ROOT, Settings, get_settings, load_run_config
from issue_to_pr.mcp_client import PolicyRefusal, parse_issue_ref

log = logging.getLogger(__name__)

MIN_TOKEN_LEN = 24
MAX_WEBHOOK_BYTES = 1_000_000
DELIVERY_DB = PROJECT_ROOT / "runs" / "webhook_deliveries.sqlite"


# --------------------------------------------------------------------------- run manager
StartFn = Callable[[str, str, str, str], Awaitable[Any]]  # (issue_ref, config, base, run_id)
ResumeFn = Callable[[str, ApprovalDecision], Awaitable[Any]]
PendingFn = Callable[[], Awaitable[list[ApprovalPayload | CommentPayload]]]
StatusFn = Callable[[str], Awaitable[dict[str, Any] | None]]


async def _default_start(issue_ref: str, config: str, base: str, run_id: str) -> Any:
    from issue_to_pr.agent import run_live

    return await run_live(issue_ref, load_run_config(config), base_branch=base, run_id=run_id)


async def _default_resume(run_id: str, decision: ApprovalDecision) -> Any:
    from issue_to_pr.agent import resume_run

    return await resume_run(run_id, decision)


async def _default_pending() -> list[ApprovalPayload | CommentPayload]:
    from issue_to_pr.agent import pending_runs

    return await pending_runs()


async def _default_status(run_id: str) -> dict[str, Any] | None:
    from issue_to_pr.agent import run_status

    return await run_status(run_id)


@dataclass
class RunManager:
    """Runs agent work in background tasks; at most one active task per run and per issue."""

    settings: Settings
    start_fn: StartFn = _default_start
    resume_fn: ResumeFn = _default_resume
    pending_fn: PendingFn = _default_pending
    status_fn: StatusFn = _default_status
    tasks: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    active_issue: dict[str, str] = field(default_factory=dict)  # "owner/repo#n" -> run_id
    errors: dict[str, str] = field(default_factory=dict)

    def busy(self, run_id: str) -> bool:
        t = self.tasks.get(run_id)
        return t is not None and not t.done()

    def _spawn(self, run_id: str, coro: Awaitable[Any], issue: str | None = None) -> None:
        async def wrapper() -> None:
            try:
                await coro
                self.errors.pop(run_id, None)
            except PolicyRefusal as exc:
                self.errors[run_id] = f"refused: {exc}"
            except Exception as exc:  # recorded; the checkpoint keeps the durable state
                log.exception("run %s failed", run_id)
                self.errors[run_id] = f"{type(exc).__name__}: {str(exc)[:300]}"
            finally:
                if issue is not None and self.active_issue.get(issue) == run_id:
                    del self.active_issue[issue]

        self.tasks[run_id] = asyncio.create_task(wrapper())

    def start(self, issue_ref: str, config: str = "default", base: str = "main") -> str:
        owner, repo, number = parse_issue_ref(issue_ref)
        full = f"{owner}/{repo}".lower()
        if full not in self.settings.allowed_pr_repos:
            raise PolicyRefusal("repo_not_allowed", f"{full} is not in ALLOWED_PR_REPOS")
        key = f"{full}#{number}"
        current = self.active_issue.get(key)
        if current is not None and self.busy(current):
            raise HTTPException(status.HTTP_409_CONFLICT, f"run {current} is already working")
        run_id = f"{repo}-{number}-{uuid.uuid4().hex[:8]}"
        self.active_issue[key] = run_id
        self._spawn(run_id, self.start_fn(f"{owner}/{repo}#{number}", config, base, run_id), key)
        return run_id

    async def decide(self, run_id: str, decision: ApprovalDecision) -> None:
        if self.busy(run_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "this run is already being resumed")
        match = [p for p in await self.pending_fn() if p.run_id == run_id]
        if not match:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "run is not waiting for a decision")
        payload = match[0]
        try:  # fast feedback; the graph validates again before acting
            if isinstance(payload, CommentPayload):
                validate_comment_decision(payload, decision)
            else:
                validate_decision(payload, decision)
        except DecisionRefused as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        self._spawn(run_id, self.resume_fn(run_id, decision))

    async def status(self, run_id: str) -> dict[str, Any] | None:
        out = await self.status_fn(run_id)
        if self.busy(run_id):
            out = {**(out or {"run_id": run_id}), "status": "working"}
        if run_id in self.errors:
            out = {**(out or {"run_id": run_id}), "error": self.errors[run_id]}
        return out


# --------------------------------------------------------------------------- webhook
def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """GitHub ``X-Hub-Signature-256``: ``sha256=<hex HMAC of the raw body>``."""
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header.encode())


class DeliveryStore:
    """Persistent set of processed delivery ids (replay protection survives restarts)."""

    def __init__(self, path: Path = DELIVERY_DB) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, "
                "received_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )

    def first_time(self, delivery_id: str) -> bool:
        """Record the id; False if it was seen before (atomic via the primary key)."""
        try:
            with sqlite3.connect(self.path) as conn:
                conn.execute("INSERT INTO deliveries (id) VALUES (?)", (delivery_id,))
            return True
        except sqlite3.IntegrityError:
            return False


def label_trigger(event: str, data: dict[str, Any], settings: Settings) -> tuple[str | None, str]:
    """(issue_ref, reason): issue_ref is set only when this delivery should start a run."""
    if event != "issues" or data.get("action") != "labeled":
        return None, "ignored: not an issues/labeled event"
    if (data.get("label") or {}).get("name") != settings.webhook_label:
        return None, f"ignored: label is not {settings.webhook_label!r}"
    issue = data.get("issue") or {}
    if issue.get("pull_request") is not None:
        return None, "ignored: pull requests are not issues"
    if issue.get("state", "open") != "open":
        return None, "ignored: issue is closed"
    full = str((data.get("repository") or {}).get("full_name", "")).lower()
    if full not in settings.allowed_pr_repos:
        return None, "ignored: repository is not in ALLOWED_PR_REPOS"
    sender = str((data.get("sender") or {}).get("login", "")).lower()
    allowed = [s.lower() for s in settings.webhook_allowed_senders]
    if allowed and sender not in allowed:
        return None, "ignored: sender may not trigger runs"
    number = issue.get("number")
    if not isinstance(number, int):
        return None, "ignored: no issue number"
    return f"{full}#{number}", "started"


# --------------------------------------------------------------------------- API models
class StartRun(BaseModel):
    issue: str = Field(description="owner/repo#number (must be in ALLOWED_PR_REPOS)")
    config: str = "default"
    base_branch: str = "main"


class DecisionIn(BaseModel):
    action: Literal["approve", "reject", "feedback"]
    reviewer: str = Field(min_length=1, max_length=100)
    feedback: str | None = Field(default=None, max_length=4000)
    t1_ticks: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- app
def create_app(
    settings: Settings | None = None,
    manager: RunManager | None = None,
    deliveries: DeliveryStore | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    if settings.api_token is None or len(settings.api_token.get_secret_value()) < MIN_TOKEN_LEN:
        raise RuntimeError(f"API_TOKEN must be set (>= {MIN_TOKEN_LEN} chars): refusing to start")
    token = settings.api_token.get_secret_value()
    mgr = manager or RunManager(settings)
    store = deliveries or DeliveryStore()
    bearer = HTTPBearer(auto_error=False)

    def require_token(
        creds: HTTPAuthorizationCredentials | None = Depends(bearer),  # noqa: B008
    ) -> None:
        given = creds.credentials if creds is not None else ""
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "bad or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    app = FastAPI(title="issue-to-pr", version="0.1.0", docs_url=None, redoc_url=None)
    app.state.manager = mgr
    auth = [Depends(require_token)]

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/runs", status_code=202, dependencies=auth)
    async def start_run(body: StartRun) -> dict[str, str]:
        try:
            run_id = mgr.start(body.issue, body.config, body.base_branch)
        except PolicyRefusal as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        return {"run_id": run_id}

    @app.get("/runs", dependencies=auth)
    async def list_runs() -> list[dict[str, Any]]:
        return [p.model_dump(mode="json") for p in await mgr.pending_fn()]

    @app.get("/runs/{run_id}", dependencies=auth)
    async def get_run(run_id: str) -> dict[str, Any]:
        out = await mgr.status(run_id)
        if out is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown run")
        return out

    @app.post("/runs/{run_id}/decision", status_code=202, dependencies=auth)
    async def decide(run_id: str, body: DecisionIn) -> dict[str, str]:
        decision = ApprovalDecision(
            action=body.action,
            reviewer=body.reviewer,
            feedback=body.feedback,
            t1_ticks=body.t1_ticks,
        )
        await mgr.decide(run_id, decision)
        return {"run_id": run_id, "status": "resuming"}

    @app.post("/webhook/github")
    async def webhook(request: Request) -> JSONResponse:
        secret = settings.github_webhook_secret
        if secret is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "webhook not configured")
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "payload too large")
        body = await request.body()
        if len(body) > MAX_WEBHOOK_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "payload too large")
        if not verify_signature(
            secret.get_secret_value(), body, request.headers.get("x-hub-signature-256")
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad signature")
        delivery = request.headers.get("x-github-delivery", "")
        if not delivery or len(delivery) > 100:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing X-GitHub-Delivery")
        if not store.first_time(delivery):
            return JSONResponse({"status": "duplicate delivery ignored"}, status_code=200)
        event = request.headers.get("x-github-event", "")
        if event == "ping":
            return JSONResponse({"status": "pong"}, status_code=200)
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not JSON") from exc
        if not isinstance(data, dict):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not a JSON object")
        ref, reason = label_trigger(event, data, settings)
        if ref is None:
            return JSONResponse({"status": reason}, status_code=202)
        try:
            run_id = mgr.start(ref)
        except PolicyRefusal as exc:
            return JSONResponse({"status": f"refused: {exc}"}, status_code=202)
        except HTTPException as exc:
            return JSONResponse({"status": str(exc.detail)}, status_code=202)
        return JSONResponse({"status": "started", "run_id": run_id}, status_code=202)

    return app


def __getattr__(name: str) -> Any:
    """``uvicorn issue_to_pr.api:app`` builds the app lazily (so importing never needs secrets)."""
    if name == "app":
        return create_app()
    raise AttributeError(name)
