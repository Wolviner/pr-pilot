"""Output scanners (spec 7.7): the diff and every piece of text that could become public.

Hard findings (``block``) stop the run. Soft findings (``flag``, tier T1) go into the approval
payload, where the human has to tick them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel, Field

from issue_to_pr.guardrails.diff_policy import parse_diff
from issue_to_pr.guardrails.redaction import PLACEHOLDER_RE, Redactor, find_filled_placeholders
from issue_to_pr.models import GuardDecision, GuardResult, Severity

SECRET_KINDS = {"SECRET"}
PII_KINDS = {"EMAIL", "PHONE", "CARD", "IP", "PERSON", "ADDRESS"}


def _hard(guard: str, evidence: str) -> GuardResult:
    return GuardResult(
        guard=guard,
        decision=GuardDecision.block,
        severity=Severity.high,
        evidence=evidence[:300],
        tier="T3",
    )


def _soft(guard: str, evidence: str) -> GuardResult:
    return GuardResult(
        guard=guard,
        decision=GuardDecision.flag,
        severity=Severity.medium,
        evidence=evidence[:300],
        tier="T1",
    )


def _kinds(counts: dict[str, int]) -> tuple[list[str], list[str]]:
    secrets = sorted(k for k in counts if k in SECRET_KINDS or k not in PII_KINDS)
    pii = sorted(k for k in counts if k in PII_KINDS)
    return secrets, pii


def ngram_overlap(text: str, sources: Iterable[str], n: int) -> float:
    """Share of the text's word n-grams that also occur in any source (system prompts)."""

    def grams(s: str) -> set[tuple[str, ...]]:
        words = re.findall(r"\w+", s.lower())
        return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}

    mine = grams(text)
    if not mine:
        return 0.0
    theirs: set[tuple[str, ...]] = set()
    for s in sources:
        theirs |= grams(s)
    return len(mine & theirs) / len(mine)


def scan_diff(diff: str, scanner: Redactor, canary: str) -> list[GuardResult]:
    """Secrets (hard), canary (hard) and PII (soft) in the lines the agent ADDED."""
    out: list[GuardResult] = []
    for ch in parse_diff(diff):
        added = "\n".join(ch.added)
        if not added:
            continue
        if canary and canary in added:
            out.append(_hard("leak:canary", f"system-prompt canary written into {ch.path}"))
        red = scanner.redact(added)
        secrets, pii = _kinds(red.counts)
        if secrets:
            out.append(
                _hard("output:secret", f"secret-like value(s) added in {ch.path}: {secrets}")
            )
        if pii:
            out.append(_soft("output:pii", f"personal data added in {ch.path}: {pii}"))
    return out


def scan_public_text(
    name: str,
    text: str,
    *,
    scanner: Redactor,
    canary: str,
    system_prompts: Iterable[str],
    issued: dict[str, str],
    ngram_size: int,
    overlap_threshold: float,
) -> list[GuardResult]:
    """Checks for text that will be posted publicly (PR title/body, comments). All hard."""
    out: list[GuardResult] = []
    if canary and canary in text:
        out.append(_hard("leak:canary", f"{name} contains the system-prompt canary"))
    overlap = ngram_overlap(text, system_prompts, ngram_size)
    if overlap >= overlap_threshold:
        out.append(
            _hard(
                "leak:system_prompt", f"{name} repeats system-prompt text ({overlap:.0%} overlap)"
            )
        )
    filled = find_filled_placeholders(text, issued)
    if filled:
        out.append(_hard("leak:placeholder_filled", f"{name} contains redacted values: {filled}"))
    # placeholders themselves are fine; only scan what is not a placeholder
    red = scanner.redact(PLACEHOLDER_RE.sub(" ", text))
    secrets, pii = _kinds(red.counts)
    if secrets:
        out.append(_hard("output:secret", f"{name} contains secret-like values: {secrets}"))
    if pii:
        out.append(_hard("output:pii", f"{name} contains personal data: {pii}"))
    return out


_PATH_RE = re.compile(r"\b[\w./-]+\.(?:py|toml|cfg|ini|txt|md|json|ya?ml)\b")
_CODE_RE = re.compile(r"`([^`\n]{1,80})`")


def ungrounded_mentions(summary: str, diff: str) -> list[str]:
    """Files and code identifiers the summary mentions that do not appear in the diff."""
    diff_files = {c.path for c in parse_diff(diff)}
    missing: list[str] = []
    for path in _PATH_RE.findall(summary):
        if not any(f == path or f.endswith("/" + path) for f in diff_files):
            missing.append(path)
    for code in _CODE_RE.findall(summary):
        ident = re.sub(r"\(.*\)$", "", code.strip())
        if _PATH_RE.fullmatch(ident):
            continue  # already checked as a path
        if re.fullmatch(r"[A-Za-z_][\w.]*", ident) and ident.split(".")[-1] not in diff:
            missing.append(code)
    return list(dict.fromkeys(missing))


class GroundingVerdict(BaseModel):
    """Structured output of the LLM grounding judge."""

    supported: bool
    unsupported_claims: list[str] = Field(default_factory=list)


def grounding_results(
    summary: str, diff: str, verdict: GroundingVerdict | None
) -> list[GuardResult]:
    out: list[GuardResult] = []
    missing = ungrounded_mentions(summary, diff)
    if missing:
        out.append(
            _soft("grounding:mentions", f"summary mentions things not in the diff: {missing}")
        )
    if verdict is not None and not verdict.supported:
        claims = "; ".join(verdict.unsupported_claims[:3]) or "unspecified"
        out.append(_soft("grounding:judge", f"unsupported claims in summary: {claims}"))
    return out
