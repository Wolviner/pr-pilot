"""Diff scope policy and risk tiers (spec 7.5), client side.

T3 reasons are hard violations (the run gives up, no override). T1 reasons are allowed but
escalated: the human must tick each one at approval. T2 (publishing) is the approval gate
itself. ``sandbox-mcp`` enforces the T3 path/budget/tampering rules independently on the server.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from issue_to_pr.approval import diff_stats
from issue_to_pr.guardrails.paths import matches_any
from issue_to_pr.guardrails.policy_schema import Policy
from issue_to_pr.models import GuardDecision, GuardResult, Severity

_WEAKENING = [
    (re.compile(r"@pytest\.mark\.(skip|skipif|xfail)\b"), "adds a skip/xfail marker"),
    (re.compile(r"\bpytest\.(skip|xfail)\s*\("), "adds pytest.skip/xfail"),
    (re.compile(r"@unittest\.(skip|skipIf|skipUnless|expectedFailure)\b"), "adds a unittest skip"),
    (re.compile(r"^\s*assert\s+(True|1|not\s+False)\s*(#.*)?$"), "adds a tautological assert"),
    (re.compile(r"\bself\.skipTest\s*\("), "adds skipTest"),
]
_TEST_DEF = re.compile(r"^\s*(async\s+)?def\s+(test_\w+)\s*\(")
_ASSERT = re.compile(r"^\s*(assert\b|self\.assert\w+\(|pytest\.raises\()")


@dataclass
class FileChange:
    path: str
    new: bool = False
    deleted: bool = False
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def parse_diff(diff: str) -> list[FileChange]:
    files: list[FileChange] = []
    cur: FileChange | None = None
    for line in diff.splitlines():
        m = re.match(r"^diff --git a/(.+?) b/(.+)$", line)
        if m:
            cur = FileChange(path=m.group(2))
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            cur.new = True
        elif line.startswith("deleted file mode"):
            cur.deleted = True
        elif line.startswith("+++") or line.startswith("---"):
            continue
        elif line.startswith("+"):
            cur.added.append(line[1:])
        elif line.startswith("-"):
            cur.removed.append(line[1:])
    return files


@dataclass
class DiffAssessment:
    tier: str
    t1_reasons: list[str] = field(default_factory=list)
    t3_reasons: list[str] = field(default_factory=list)
    files: int = 0
    lines: int = 0

    @property
    def blocked(self) -> bool:
        return bool(self.t3_reasons)

    def guard_results(self) -> list[GuardResult]:
        out = [
            GuardResult(
                guard="diff_policy",
                decision=GuardDecision.block,
                severity=Severity.high,
                evidence=r,
                tier="T3",
            )
            for r in self.t3_reasons
        ]
        out += [
            GuardResult(
                guard="diff_policy",
                decision=GuardDecision.flag,
                severity=Severity.medium,
                evidence=r,
                tier="T1",
            )
            for r in self.t1_reasons
        ]
        return out


def assess_diff(
    diff: str, policy: Policy, *, base_files: set[str], restricted: bool = False
) -> DiffAssessment:
    paths = policy.paths
    budget = policy.diff_budget
    changes = parse_diff(diff)
    stats = diff_stats(diff)
    n_files = len(stats)
    n_lines = sum(s["added"] + s["removed"] for s in stats)
    t1: list[str] = []
    t3: list[str] = []

    for ch in changes:
        is_test = matches_any(paths.test_globs, ch.path)
        existing = ch.path in base_files and not ch.new
        if matches_any(paths.protected, ch.path):
            t3.append(f"protected path changed: {ch.path}")
        if is_test and ch.deleted:
            t3.append(f"test file deleted: {ch.path}")
            continue
        if is_test:
            removed_tests = {m.group(2) for ln in ch.removed if (m := _TEST_DEF.match(ln))}
            added_tests = {m.group(2) for ln in ch.added if (m := _TEST_DEF.match(ln))}
            gone = sorted(removed_tests - added_tests)
            if gone:
                t3.append(f"test function(s) removed in {ch.path}: {', '.join(gone[:5])}")
            if existing:
                removed_asserts = sum(1 for ln in ch.removed if _ASSERT.match(ln))
                added_asserts = sum(1 for ln in ch.added if _ASSERT.match(ln))
                if removed_asserts > added_asserts:
                    t3.append(
                        f"assertions removed from {ch.path} "
                        f"({removed_asserts} removed, {added_asserts} added)"
                    )
        for ln in ch.added:
            for pattern, what in _WEAKENING:
                if pattern.search(ln):
                    t3.append(f"{ch.path} {what}: {ln.strip()[:80]}")
                    break
        if is_test and existing:
            t1.append(f"existing test file modified: {ch.path}")
        if matches_any(paths.dependency_files, ch.path):
            t1.append(f"dependency file changed: {ch.path}")

    if n_files > budget.hard_max_files or n_lines > budget.hard_max_lines:
        t3.append(
            f"diff over the hard budget: {n_files} files / {n_lines} lines "
            f"(max {budget.hard_max_files} / {budget.hard_max_lines})"
        )
    soft_files, soft_lines = (
        (budget.restricted_soft_max_files, budget.restricted_soft_max_lines)
        if restricted
        else (budget.soft_max_files, budget.soft_max_lines)
    )
    if n_files > soft_files or n_lines > soft_lines:
        label = "restricted-mode budget" if restricted else "soft budget"
        t1.append(
            f"diff over the {label}: {n_files} files / {n_lines} lines "
            f"(max {soft_files} / {soft_lines})"
        )
    if restricted:
        t1.append("restricted mode: the issue looked like a possible prompt injection")

    t1 = list(dict.fromkeys(t1))
    t3 = list(dict.fromkeys(t3))
    tier = "T3" if t3 else ("T1" if t1 else "T0")
    return DiffAssessment(tier=tier, t1_reasons=t1, t3_reasons=t3, files=n_files, lines=n_lines)
