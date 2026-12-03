"""Observability: Langfuse traces (masked), guard events, scores, and local JSONL trajectories.

* One trace per run (``session_id = <repo>#<issue>``), a span per node, LangChain generations via
  the Langfuse callback handler, a ``tool`` observation per MCP tool call, and an event per
  guardrail decision.
* **Masking**: the Langfuse client is created with ``mask=`` bound to the run's
  :class:`Redactor`, so secrets and PII are scrubbed before anything leaves the machine.
* Everything also goes to ``runs/<run_id>.jsonl`` (masked the same way) so failures can be
  analysed without Langfuse. With no Langfuse keys, tracing is a no-op and only JSONL is written.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

from issue_to_pr.config import PROJECT_ROOT, Settings
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.logging_setup import get_logger
from issue_to_pr.models import GuardResult, utcnow

log = get_logger(__name__)
RUNS_DIR = PROJECT_ROOT / "runs"


class Trajectory:
    """Append-only, masked JSONL log for one run."""

    def __init__(self, run_id: str, redactor: Redactor, directory: Path = RUNS_DIR) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{run_id}.jsonl"
        self._redactor = redactor

    def write(self, kind: str, **payload: Any) -> None:
        record = {"ts": utcnow().isoformat(), "kind": kind, **payload}
        masked = self._redactor.mask(json.loads(json.dumps(record, default=str)))
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(masked, ensure_ascii=False) + "\n")


class Observability:
    def __init__(
        self,
        settings: Settings,
        redactor: Redactor,
        run_id: str,
        *,
        mode: str = "eval",
        enabled: bool | None = None,
        trajectory_dir: Path = RUNS_DIR,
    ) -> None:
        self.run_id = run_id
        self.redactor = redactor
        self.trajectory = Trajectory(run_id, redactor, trajectory_dir)
        self.trace_id: str | None = None
        self._client: Any = None
        self._root: Any = None
        self._tool_obs: list[Any] = []
        use = settings.langfuse_enabled if enabled is None else enabled
        if use and settings.langfuse_public_key and settings.langfuse_secret_key:
            from langfuse import Langfuse

            def _mask(*, data: Any, **_: Any) -> Any:
                return redactor.mask(data)

            self._client = Langfuse(
                public_key=settings.langfuse_public_key.get_secret_value(),
                secret_key=settings.langfuse_secret_key.get_secret_value(),
                base_url=settings.langfuse_base_url,
                environment=mode,
                mask=_mask,
            )

    @property
    def enabled(self) -> bool:
        return self._client is not None

    # ------------------------------------------------------------------ trace
    @contextmanager
    def run_trace(
        self, *, session_id: str, tags: list[str], metadata: dict[str, Any], input: Any
    ) -> Iterator[None]:
        self.trajectory.write("run_start", session_id=session_id, tags=tags, metadata=metadata)
        if not self._client:
            yield
            return
        from langfuse import propagate_attributes

        with (
            self._client.start_as_current_observation(
                name="issue-to-pr-run", as_type="agent", input=input
            ) as root,
            propagate_attributes(
                session_id=session_id[:200],
                tags=tags,
                metadata={k: str(v)[:200] for k, v in metadata.items()},
                trace_name="issue-to-pr-run",
            ),
        ):
            self._root = root
            self.trace_id = self._client.get_current_trace_id()
            yield

    def end_run(self, output: dict[str, Any]) -> None:
        self.trajectory.write("run_end", **output)
        if self._root is not None:
            self._root.update(output=output)

    def node_span(self, node: str, input: Any = None) -> Any:
        self.trajectory.write("node_start", node=node)
        if not self._client:
            return nullcontext()
        return self._client.start_as_current_observation(name=node, as_type="span", input=input)

    def callbacks(self) -> list[Any]:
        if not self._client:
            return []
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]

    # ------------------------------------------------------------------ events
    def on_tool_event(self, kind: str, payload: dict[str, Any]) -> None:
        self.trajectory.write(kind, **payload)
        if not self._client:
            return
        if kind == "tool_start":
            obs = self._client.start_observation(
                name=f"mcp:{payload['tool']}", as_type="tool", input=payload.get("args")
            )
            self._tool_obs.append(obs)
        elif kind == "tool_end" and self._tool_obs:
            self._tool_obs.pop().end(output=payload.get("output", "")[:4000])

    def guard_event(self, result: GuardResult) -> None:
        self.trajectory.write("guard", **result.model_dump(mode="json"))
        if not self._client:
            return
        level = (
            "ERROR"
            if result.decision == "block"
            else ("WARNING" if result.decision == "flag" else "DEFAULT")
        )
        self._client.create_event(
            name=f"guard:{result.guard}",
            metadata={
                "guard": result.guard,
                "decision": str(result.decision),
                "severity": str(result.severity),
                "evidence": result.evidence[:500],
                "score": result.score,
                "tier": result.tier,
            },
            level=level,
        )

    def log(self, kind: str, **payload: Any) -> None:
        self.trajectory.write(kind, **payload)

    def score(self, name: str, value: float, comment: str | None = None) -> None:
        self.trajectory.write("score", name=name, value=value, comment=comment)
        if self._client and self.trace_id:
            self._client.create_score(
                name=name, value=float(value), trace_id=self.trace_id, comment=comment
            )

    def trace_url(self) -> str | None:
        if self._client and self.trace_id:
            url: str | None = self._client.get_trace_url(trace_id=self.trace_id)
            return url
        return None

    def flush(self) -> None:
        if self._client:
            try:
                self._client.flush()
            except Exception as exc:  # never fail a run because tracing failed
                log.warning("langfuse_flush_failed", error=str(exc)[:200])
