"""Gradio approval UI: renders the same ApprovalPayload as the CLI and talks to the API.

    uv run python -m issue_to_pr.ui      # serves on 127.0.0.1:7860, API at $API_URL

* Login is required (``UI_USERNAME`` / ``UI_PASSWORD``); without them the UI refuses to start.
* The reviewer recorded on a decision is the logged-in UI user, not a free-text field.
* Every untrusted text (issue, diff, PR body, test output, findings) is shown inside fenced code
  blocks, so a hostile issue cannot put clickable links or markup into the approval page.
* The UI holds no authority of its own: the API and the graph validate every decision again.
"""

from __future__ import annotations

import re
from typing import Any

import gradio as gr
import httpx

from issue_to_pr.approval import ApprovalPayload, CommentPayload, parse_payload
from issue_to_pr.config import Settings, get_settings

MIN_PASSWORD_LEN = 12


def fence(text: str, lang: str = "") -> str:
    """A code fence longer than any backtick run inside ``text`` (no break-out)."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{lang}\n{text.rstrip()}\n{ticks}"


def render_sections(p: ApprovalPayload | CommentPayload) -> dict[str, str]:
    """Markdown per section. Trusted labels in markdown; untrusted values always fenced."""
    if isinstance(p, CommentPayload):
        head = (
            f"### Post a give-up comment on `{p.repo}#{p.number}`?\n\n"
            f"expires {p.expires_at:%Y-%m-%d %H:%M} UTC"
        )
        if p.error:
            head = f"**Previous decision refused:**\n{fence(p.error)}\n\n" + head
        return {
            "issue": head + "\n\nReason:\n" + fence(p.reason),
            "diff": "Comment body:\n" + fence(p.body),
            "tests": "",
            "findings": "",
            "guardrails": "",
            "usage": "",
            "actions": "On approval: this comment is posted. Reject posts nothing.",
        }
    i, d, t, f, g, u, a = p.issue, p.diff, p.tests, p.findings, p.guardrails, p.usage, p.actions
    issue = (
        f"### [1] Issue `{i.repo}#{i.number}`\n\nexpires {p.expires_at:%Y-%m-%d %H:%M} UTC\n\n"
        + fence(f"{i.title}\n\n{i.sanitized_body}")
        + "\n\nScope router decision:\n"
        + fence(str(i.scope_decision or "n/a"))
    )
    if p.error:
        issue = f"**Previous decision refused:**\n{fence(p.error)}\n\n" + issue
    files = "\n".join(
        f"| `{x['path']}` | {'new' if x.get('new') else ''} | +{x['added']} | -{x['removed']} |"
        for x in d.files
    )
    t1 = "".join(f"\n- **T1:** {fence(r)}" for r in d.t1_reasons)
    diff = (
        f"### [2] Diff: risk tier **{d.risk_tier}**, sha256 `{d.diff_sha256[:12]}`\n\n"
        f"| file | | added | removed |\n|---|---|---|---|\n{files}\n{t1}\n\n"
        + fence(d.diff, "diff")
    )
    tests = (
        f"### [3] Tests\n\n{fence(t.command)}\n\nbefore: `{t.before}`  \nafter: `{t.after}`"
        + (f"\n\nreproduction test: {fence(t.repro_test)}" if t.repro_test else "")
        + (
            f"\n\nfailure output (trimmed):\n{fence(t.failure_output[-1500:])}"
            if t.failure_output
            else ""
        )
    )
    lines = [
        f"[{x.get('severity')}] {x.get('source')}: {x.get('message')}"
        for x in [*f.static_scan, *f.output_scan]
    ]
    if f.review:
        lines.append(f"self-review: {f.review.get('verdict')} - {f.review.get('summary', '')}")
        lines += [f"  * {x}" for x in f.review.get("issues", [])]
    findings = "### [4] Findings\n\n" + (fence("\n".join(lines)) if lines else "none")
    glines = [f"{x.get('guard')}: {x.get('decision')} {x.get('evidence', '')}" for x in g.findings]
    guardrails = (
        f"### [5] Guardrails\n\ninjection score: `{g.injection_score}`, restricted mode: "
        f"`{g.restricted_mode}`, redactions: `{g.redactions or 'none'}`\n\n"
        + (fence("\n".join(glines)) if glines else "")
    )
    trace = u.trace_url if u.trace_url and u.trace_url.startswith("https://") else None
    usage = (
        f"### [6] Usage\n\n${u.cost_usd:.4f}, tokens {u.tokens_in}/{u.tokens_out}, turns "
        f"{u.turns}, tool calls {u.tool_calls}, {u.elapsed_s:.0f}s\n\n"
        + (f"[Langfuse trace]({trace})" if trace else "trace: n/a (Langfuse off)")
    )
    mode = "DRY RUN (nothing is published)" if a.dry_run else "LIVE"
    actions = (
        f"### [7] On approval ({mode})\n\nrepo `{a.repo}`, branch `{a.branch}` -> "
        f"`{a.base_branch}`\n\nfiles:\n{fence(chr(10).join(a.files))}\n\nPR title:\n"
        + fence(a.pr_title)
        + (f"\n\nPR body:\n{fence(a.pr_body, 'markdown')}" if a.pr_body else "")
    )
    return {
        "issue": issue,
        "diff": diff,
        "tests": tests,
        "findings": findings,
        "guardrails": guardrails,
        "usage": usage,
        "actions": actions,
    }


class ApiClient:
    """Thin authenticated client for the service API."""

    def __init__(self, base_url: str, token: str, transport: Any = None) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
            transport=transport,
        )

    def pending(self) -> list[ApprovalPayload | CommentPayload]:
        r = self._http.get("/runs")
        r.raise_for_status()
        return [parse_payload(x) for x in r.json()]

    def decide(
        self, run_id: str, action: str, reviewer: str, feedback: str | None, ticks: list[str]
    ) -> tuple[bool, str]:
        r = self._http.post(
            f"/runs/{run_id}/decision",
            json={"action": action, "reviewer": reviewer, "feedback": feedback, "t1_ticks": ticks},
        )
        if r.status_code == 202:
            return True, f"{action} sent for {run_id}; the run is resuming."
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        return False, f"refused ({r.status_code}): {detail}"


def label(p: ApprovalPayload | CommentPayload) -> str:
    if isinstance(p, CommentPayload):
        return f"{p.run_id} | {p.repo}#{p.number} | give-up comment"
    return f"{p.run_id} | {p.issue.repo}#{p.issue.number} | tier {p.diff.risk_tier}"


def build_ui(api: ApiClient) -> Any:
    sections = ["issue", "diff", "tests", "findings", "guardrails", "usage", "actions"]

    def refresh() -> Any:
        runs = api.pending()
        return gr.update(choices=[(label(p), p.run_id) for p in runs], value=None)

    def show(run_id: str | None) -> list[Any]:
        match = [p for p in api.pending() if p.run_id == run_id] if run_id else []
        if not match:
            return [gr.update(value="")] * len(sections) + [gr.update(choices=[], value=[])]
        p = match[0]
        md = render_sections(p)
        reasons = p.diff.t1_reasons if isinstance(p, ApprovalPayload) else []
        return [gr.update(value=md[s]) for s in sections] + [gr.update(choices=reasons, value=[])]

    def decide(
        action: str, run_id: str | None, feedback: str, ticks: list[str], request: gr.Request
    ) -> str:
        if not run_id:
            return "Pick a run first."
        reviewer = getattr(request, "username", None)
        if not reviewer:
            return "Not logged in."
        _ok, msg = api.decide(run_id, action, reviewer, feedback or None, ticks or [])
        return msg

    def handler(action: str) -> Any:
        # gr.Request is injected only into a parameter annotated with it.
        def on_click(
            run_id: str | None, feedback: str, ticks: list[str], request: gr.Request
        ) -> str:
            return decide(action, run_id, feedback, ticks, request)

        return on_click

    with gr.Blocks(title="issue-to-pr approvals") as demo:
        gr.Markdown(
            "## Pending approvals\nNothing is published until you approve, and the server "
            "re-checks every decision (expiry, T1 ticks, diff hash)."
        )
        with gr.Row():
            pick = gr.Dropdown(label="Run", choices=[], interactive=True)
            reload = gr.Button("Refresh")
        boxes = {s: gr.Markdown() for s in sections}
        ticks = gr.CheckboxGroup(label="Tick every T1 reason to approve", choices=[])
        feedback = gr.Textbox(label="Feedback (sends the run back to edit)", lines=3)
        with gr.Row():
            approve_btn = gr.Button("Approve", variant="primary")
            reject_btn = gr.Button("Reject", variant="stop")
            feedback_btn = gr.Button("Send feedback")
        result = gr.Markdown()

        reload.click(refresh, outputs=pick)
        demo.load(refresh, outputs=pick)
        pick.change(show, inputs=pick, outputs=[*boxes.values(), ticks])
        for btn, action in (
            (approve_btn, "approve"),
            (reject_btn, "reject"),
            (feedback_btn, "feedback"),
        ):
            btn.click(
                handler(action),
                inputs=[pick, feedback, ticks],
                outputs=result,
            )
    return demo


def ui_auth(settings: Settings) -> tuple[str, str]:
    if not settings.ui_username or settings.ui_password is None:
        raise RuntimeError("UI_USERNAME and UI_PASSWORD must be set: refusing to start the UI")
    password = settings.ui_password.get_secret_value()
    if len(password) < MIN_PASSWORD_LEN:
        raise RuntimeError(f"UI_PASSWORD must be at least {MIN_PASSWORD_LEN} characters")
    return settings.ui_username, password


def main() -> None:
    import argparse

    import uvicorn
    from fastapi import FastAPI

    parser = argparse.ArgumentParser(prog="issue-to-pr-ui")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    args = parser.parse_args()
    settings = get_settings()
    auth = ui_auth(settings)
    if settings.api_token is None:
        raise RuntimeError("API_TOKEN must be set (the UI calls the API with it)")
    api = ApiClient(settings.api_url, settings.api_token.get_secret_value())
    app = gr.mount_gradio_app(
        FastAPI(docs_url=None, redoc_url=None), build_ui(api), path="/", auth=auth
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
