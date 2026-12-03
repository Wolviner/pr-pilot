"""PolicyEngine: one entry point from the graph to every policy decision in ``policy.yaml``.

The engine is pure code over the loaded :class:`Policy`. ``sandbox-mcp`` reads the same YAML
with an independent implementation (``server_policy.py``) so a bug here can't open both layers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from issue_to_pr.guardrails.diff_policy import DiffAssessment, assess_diff
from issue_to_pr.guardrails.injection import (
    HeuristicResult,
    InjectionVerdict,
    heuristic_score,
    injection_result,
)
from issue_to_pr.guardrails.paths import matches_any
from issue_to_pr.guardrails.policy_schema import Policy
from issue_to_pr.guardrails.scope import ScopeDecision, scope_result
from issue_to_pr.models import GuardDecision, GuardResult, Severity

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def added_line_numbers(diff: str) -> dict[str, set[int]]:
    """New-file line numbers of every added line, per path."""
    out: dict[str, set[int]] = {}
    path: str | None = None
    line_no = 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
            continue
        m = _HUNK.match(line)
        if m:
            line_no = int(m.group(1))
            continue
        if path is None or line.startswith("---"):
            continue
        if line.startswith("+"):
            out.setdefault(path, set()).add(line_no)
            line_no += 1
        elif line.startswith("-"):
            continue
        else:
            line_no += 1
    return out


@dataclass
class PolicyEngine:
    policy: Policy

    # ---------------------------------------------------------------- input side
    def injection(
        self, text: str, *, hidden_content: bool, llm: InjectionVerdict | None = None
    ) -> tuple[GuardResult, HeuristicResult]:
        heur = heuristic_score(text, hidden_content=hidden_content)
        return injection_result(heur, llm, self.policy.injection), heur

    def scope(self, decision: ScopeDecision) -> GuardResult:
        return scope_result(decision, self.policy.scope_router)

    # ---------------------------------------------------------------- code side
    def is_protected(self, path: str) -> bool:
        return matches_any(self.policy.paths.protected, path)

    def assess_diff(self, diff: str, base_files: set[str], restricted: bool) -> DiffAssessment:
        return assess_diff(diff, self.policy, base_files=base_files, restricted=restricted)

    def static_findings(self, scan: dict[str, Any], diff: str) -> list[GuardResult]:
        """Bandit findings on lines this diff added (pre-existing issues are not the agent's).

        ``assert`` (B101) in test files is normal pytest style and ignored.
        """
        added = added_line_numbers(diff)
        out: list[GuardResult] = []
        for r in scan.get("results", []):
            path = str(r.get("path") or "").removeprefix("./")
            if r.get("test_id") == "B101" and matches_any(self.policy.paths.test_globs, path):
                continue
            if int(r.get("line") or -1) not in added.get(path, set()):
                continue
            out.append(
                GuardResult(
                    guard="static_scan",
                    decision=GuardDecision.flag,
                    severity=Severity.high if r.get("severity") == "HIGH" else Severity.medium,
                    evidence=f"{path}:{r.get('line')} {r.get('test_id')} {r.get('message')}"[:300],
                    tier="T1",
                )
            )
        return out
