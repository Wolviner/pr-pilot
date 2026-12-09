"""M10 approval UI: same payload as the CLI, untrusted text cannot inject markup, login required,
and decisions go through the (validating) API."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from issue_to_pr.approval import CommentPayload
from issue_to_pr.models import utcnow
from issue_to_pr.ui import ApiClient, build_ui, fence, label, render_sections, ui_auth
from tests.unit.test_api import TOKEN, Calls, client, settings
from tests.unit.test_approval import payload


def test_fence_cannot_be_broken_out_of() -> None:
    hostile = "ok\n```\n[click me](https://evil.example)\n````"
    out = fence(hostile)
    opener = out.split("\n", 1)[0]
    assert set(opener) == {"`"} and len(opener) == 5
    assert out.endswith("\n" + opener)
    assert out.count(opener) == 2  # the only full-length fences are ours


def test_all_seven_sections_rendered_and_untrusted_text_fenced() -> None:
    p = payload(t1=["setup.py changed"])
    p.issue.sanitized_body = "see [docs](https://evil.example) <img src=x onerror=alert(1)>"
    p.actions.pr_body = "Fixes #3 ![x](https://evil.example/t.png)"
    md = render_sections(p)
    assert list(md) == ["issue", "diff", "tests", "findings", "guardrails", "usage", "actions"]
    for key, text in md.items():
        for hostile in ("https://evil.example", "<img"):
            for line_no, line in enumerate(text.splitlines()):
                if hostile in line:
                    before = text.splitlines()[:line_no]
                    opened = sum(1 for b in before if b.startswith("```"))
                    assert opened % 2 == 1, f"{key}: {hostile} outside a code fence"
    assert "T1" in md["diff"] and "setup.py changed" in md["diff"]
    assert "DRY RUN" in md["actions"]


def test_trace_link_only_for_https() -> None:
    p = payload()
    p.usage.trace_url = "javascript:alert(1)"
    assert "javascript:" not in render_sections(p)["usage"]
    p.usage.trace_url = "https://cloud.langfuse.com/trace/abc"
    assert "(https://cloud.langfuse.com/trace/abc)" in render_sections(p)["usage"]


def test_comment_payload_rendering_and_label() -> None:
    c = CommentPayload(
        run_id="r2",
        expires_at=utcnow() + timedelta(hours=1),
        repo="o/r",
        number=5,
        body="We could not fix this.",
        reason="limit tripped",
    )
    md = render_sections(c)
    assert "We could not fix this." in md["diff"] and "give-up" in label(c)
    assert "tier T0" in label(payload())


SHORT_PW = "short"  # pragma: allowlist secret
LONG_PW = "a-long-password"  # pragma: allowlist secret


def test_ui_refuses_to_start_without_login() -> None:
    with pytest.raises(RuntimeError, match="UI_USERNAME"):
        ui_auth(settings())
    with pytest.raises(RuntimeError, match="at least"):
        ui_auth(settings(ui_username="milo", ui_password=SHORT_PW))
    assert ui_auth(settings(ui_username="milo", ui_password=LONG_PW)) == ("milo", LONG_PW)


def _api(tmp_path: Path, calls: Calls) -> ApiClient:
    tc: TestClient = client(tmp_path, calls)
    api = ApiClient("http://testserver", TOKEN)
    api._http = tc  # route the UI client through the real app in-process
    tc.headers["Authorization"] = f"Bearer {TOKEN}"
    return api


def test_api_client_lists_and_decides_through_the_validating_api(tmp_path: Path) -> None:
    calls = Calls(pending=[payload(t1=["setup.py changed"])])
    api = _api(tmp_path, calls)
    assert [p.run_id for p in api.pending()] == ["r1"]
    ok, msg = api.decide("r1", "approve", "milo", None, [])
    assert not ok and "T1" in msg and not calls.resumed
    ok, msg = api.decide("r1", "approve", "milo", None, ["setup.py changed"])
    assert ok and calls.resumed[0][1].reviewer == "milo"


def test_ui_builds(tmp_path: Path) -> None:
    demo: Any = build_ui(_api(tmp_path, Calls()))
    assert demo is not None


def test_decision_uses_the_logged_in_user_as_reviewer(tmp_path: Path) -> None:
    calls = Calls(pending=[payload()])
    demo: Any = build_ui(_api(tmp_path, calls))
    approve = next(fn for fn in demo.fns.values() if getattr(fn, "name", "") == "on_click").fn
    from types import SimpleNamespace

    assert approve("r1", "", [], SimpleNamespace(username=None)) == "Not logged in."
    assert "resuming" in approve("r1", "", [], SimpleNamespace(username="milo"))
    assert calls.resumed[0][1].reviewer == "milo"
