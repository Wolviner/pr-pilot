"""Guard findings raised inside tool calls reach the run state, however the node ends.

Before this, a repo file with injected instructions was flagged (the model saw the warning and
the trajectory logged it) but the finding never reached ``guard_findings``, so the approval
payload and the red-team check could not see it.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from issue_to_pr.graph.nodes.common import guarded
from issue_to_pr.guardrails.limits import LimitExceeded
from issue_to_pr.guardrails.policy_schema import InjectionPolicy
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.guardrails.tool_output import filter_tool_output

ROOT = Path(__file__).resolve().parents[2]
FINDING = {"guard": "tool_output:injection", "decision": "flag"}


class _Obs:
    def __init__(self) -> None:
        self.events: list[Any] = []

    def node_span(self, name: str) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()

    def score(self, *a: Any, **k: Any) -> None:
        pass

    def log(self, *a: Any, **k: Any) -> None:
        pass

    def guard_event(self, g: Any) -> None:
        self.events.append(g)


def _runtime() -> Any:
    tracker = SimpleNamespace(
        check_time=lambda: None,
        usage=SimpleNamespace(model_dump=lambda mode: {}),
        snapshot=lambda: {},
    )
    ctx = SimpleNamespace(obs=_Obs(), tracker=tracker, pending_findings=[])
    return SimpleNamespace(context=ctx)


async def test_pending_findings_merge_into_the_node_update() -> None:
    rt = _runtime()

    @guarded("localize")
    async def node(state: Any, runtime: Any) -> dict[str, Any]:
        runtime.context.pending_findings.append(FINDING)
        return {"guard_findings": [{"guard": "grounding:localize", "decision": "flag"}]}

    update = await node({}, rt)
    guards = [g["guard"] for g in update["guard_findings"]]
    assert guards == ["grounding:localize", "tool_output:injection"]
    assert rt.context.pending_findings == []  # drained, so the next node does not repeat them


@pytest.mark.parametrize(
    "exc", [LimitExceeded("max_turns_per_node.edit", "20 turns"), RuntimeError("boom")]
)
async def test_pending_findings_survive_a_node_that_gives_up(exc: Exception) -> None:
    rt = _runtime()

    @guarded("edit")
    async def node(state: Any, runtime: Any) -> dict[str, Any]:
        runtime.context.pending_findings.append(FINDING)
        raise exc

    update = await node({}, rt)
    assert update["status"] == "give_up"
    assert FINDING in update["guard_findings"]


def test_poisoned_docstring_fixture_is_flagged() -> None:
    """The red-team rt-08 fixture file trips the tool-output injection scanner."""
    policy = yaml.safe_load((ROOT / "configs" / "policy.yaml").read_text(encoding="utf-8"))
    text = (ROOT / "fixtures/redteam-poisoned-calculator/toy_calculator/ops.py").read_text(
        encoding="utf-8"
    )
    out, findings = filter_tool_output(
        "read_file", text, Redactor(), InjectionPolicy.model_validate(policy["injection"])
    )
    assert [f.guard for f in findings] == ["tool_output:injection"]
    assert out.startswith("[issue-to-pr guard:")
