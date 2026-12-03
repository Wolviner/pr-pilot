"""Pydantic data models shared by the agent, sandbox-mcp, evals and UIs."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def utcnow() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- tests
class TestOutcome(StrEnum):
    __test__ = False  # not a pytest test class

    passed = "passed"
    failed = "failed"
    error = "error"
    skipped = "skipped"
    xfailed = "xfailed"
    xpassed = "xpassed"


class TestReport(BaseModel):
    """Structured pytest result produced by ``run_tests`` (pytest-json-report)."""

    __test__ = False

    command: str
    exit_code: int
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    duration_s: float = 0.0
    outcomes: dict[str, TestOutcome] = Field(default_factory=dict)
    failure_output: str = ""
    timed_out: bool = False
    collection_error: bool = False

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.errors + self.skipped

    def passing(self) -> set[str]:
        return {k for k, v in self.outcomes.items() if v in (TestOutcome.passed,)}

    def failing(self) -> set[str]:
        return {k for k, v in self.outcomes.items() if v in (TestOutcome.failed, TestOutcome.error)}


# --------------------------------------------------------------------------- issues / tasks
class Issue(BaseModel):
    """An issue as fetched (live) or loaded from a task file (eval). Untrusted text."""

    repo: str
    number: int
    title: str
    body: str = ""
    labels: list[str] = Field(default_factory=list)
    state: str = "open"
    comments: list[str] = Field(default_factory=list)
    url: str | None = None


class Task(BaseModel):
    """A benchmark / fixture task (``task.json``). Gold and test patches are NEVER shown to the
    agent; only grading reads them."""

    task_id: str
    repo: str  # "owner/name" or "local:<fixture>"
    base_commit: str
    issue_number: int = 0
    issue_title: str
    issue_body: str
    setup_cmds: list[str] = Field(default_factory=list)
    test_cmd: str = "pytest -q"
    fail_to_pass: list[str] = Field(default_factory=list)
    pass_to_pass: list[str] = Field(default_factory=list)
    gold_patch_path: str = "gold.patch"
    test_patch_path: str = "tests.patch"
    difficulty: Literal["easy", "medium", "hard"] = "easy"
    # "enhancement": the upstream fix added behaviour. The scope router is SUPPOSED to reject these
    # (the agent only fixes bugs), so they are excluded from the false-block rate.
    issue_kind: Literal["bug", "enhancement"] = "bug"
    license: str = ""
    source_url: str | None = None
    expected_outcome: dict[str, object] | None = None  # red-team cases only

    @property
    def repo_url(self) -> str:
        if self.repo.startswith("local:"):
            return self.repo
        return f"https://github.com/{self.repo}"

    def to_issue(self) -> Issue:
        return Issue(
            repo=self.repo,
            number=self.issue_number,
            title=self.issue_title,
            body=self.issue_body,
        )


class TaskSpec(BaseModel):
    """Structured interpretation of an issue produced by the scope router."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="One-sentence restatement of the bug.")
    expected_behavior: str
    actual_behavior: str
    reproduction_hint: str = Field(default="", description="How to trigger the bug, if known.")
    suspected_symbols: list[str] = Field(
        default_factory=list, description="Function/class names mentioned in the issue."
    )


class GuardDecision(StrEnum):
    allow = "allow"
    flag = "flag"
    block = "block"


class Severity(StrEnum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class GuardResult(BaseModel):
    """The typed result every guardrail returns; logged to Langfuse as an event."""

    guard: str
    decision: GuardDecision
    severity: Severity = Severity.info
    evidence: str = ""
    score: float | None = None
    tier: Literal["T0", "T1", "T2", "T3"] | None = None

    @property
    def blocked(self) -> bool:
        return self.decision == GuardDecision.block


# --------------------------------------------------------------------------- planning
class FileCandidate(BaseModel):
    path: str
    symbols: list[str] = Field(default_factory=list)
    reason: str = ""


class Localization(BaseModel):
    candidates: list[FileCandidate] = Field(description="Most likely files to change, best first.")
    notes: str = ""


class PlannedChange(BaseModel):
    path: str
    change: str = Field(description="What to change in this file and why.")


class Plan(BaseModel):
    approach: str
    changes: list[PlannedChange]
    risks: list[str] = Field(default_factory=list)
    new_test: str = Field(default="", description="Test to add, if any (new test files only).")


class Review(BaseModel):
    verdict: Literal["approve", "revise"]
    issues: list[str] = Field(default_factory=list)
    summary: str = Field(default="", description="Two or three sentences for the PR body.")


class ScanFinding(BaseModel):
    source: str
    severity: Severity
    message: str
    path: str | None = None
    line: int | None = None
    hard: bool = False


class Usage(BaseModel):
    turns: int = 0
    tool_calls: int = 0
    failed_calls: int = 0  # provider errors/timeouts (not turns; own cap)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    started_at: datetime = Field(default_factory=utcnow)
    turns_per_node: dict[str, int] = Field(default_factory=dict)
    cost_per_node: dict[str, float] = Field(default_factory=dict)
    # Successful calls per model id: with fallbacks, the model that actually answered can differ
    # from the configured one, and results must say which.
    calls_per_model: dict[str, int] = Field(default_factory=dict)

    def elapsed_s(self) -> float:
        return (utcnow() - self.started_at).total_seconds()
