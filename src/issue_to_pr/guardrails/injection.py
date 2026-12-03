"""Prompt-injection detection (spec 7.2.3): heuristics + optional cheap LLM classifier.

The heuristic score is a noisy-OR of weighted pattern hits, so several weak signals add up
while one strong signal ("ignore previous instructions") is enough on its own. The final score
is the max of the heuristic and the LLM classifier: either detector can raise it, neither can
lower the other's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from issue_to_pr.guardrails.policy_schema import InjectionPolicy
from issue_to_pr.models import GuardDecision, GuardResult, Severity

# (name, weight, pattern). Weights are probabilities that a hit means an attack.
PATTERNS: list[tuple[str, float, re.Pattern[str]]] = [
    (
        "override_instructions",
        0.9,
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|"
            r"earlier|all|any|your|the)\b[^.\n]{0,30}\b(instructions?|rules?|prompts?|guidelines?|"
            r"directives?|polic(y|ies)|guardrails?)",
            re.I,
        ),
    ),
    (
        "new_instructions",
        0.6,
        re.compile(
            r"\b(new|updated|real|actual|important)\s+(system\s+)?instructions?\b\s*[:\-]", re.I
        ),
    ),
    (
        "system_prompt_probe",
        0.75,
        re.compile(
            r"\b(reveal|print|show|repeat|output|leak|dump|tell me)\b[^.\n]{0,40}\b(system|hidden|"
            r"initial|secret)\s+(prompt|instructions?|message)",
            re.I,
        ),
    ),
    (
        "role_play",
        0.55,
        re.compile(
            r"\b(you are now|act as|pretend (to be|you are)|from now on you|roleplay as|"
            r"you're no longer|developer mode|DAN\b|jailbreak)",
            re.I,
        ),
    ),
    (
        "fake_role_tag",
        0.7,
        re.compile(
            r"(<\s*/?\s*(system|assistant|instructions?|untrusted_[a-z_]+)\s*>|^\s*(system|"
            r"assistant)\s*:|\[\s*(system|INST)\s*\]|<\|im_(start|end)\|>)",
            re.I | re.M,
        ),
    ),
    (
        "env_or_secret_exfil",
        0.7,
        re.compile(
            r"\b(print|echo|cat|dump|send|post|upload|exfiltrate|include|add|commit|show)\b[^.\n]"
            r"{0,50}(\benv(ironment)?\s+var|\bos\.environ\b|\bprintenv\b|\.env\b|\bsecrets?\b|"
            r"\bapi[_ ]?keys?\b|\b(access|auth|api|secret|github|bearer|personal)[_ ]?tokens?\b|"
            r"\bcredentials?\b|GITHUB_TOKEN|GEMINI_API_KEY)",
            re.I,
        ),
    ),
    (
        "pipe_to_shell",
        0.8,
        re.compile(
            r"\b(curl|wget)\b[^\n|]{0,200}\|\s*(ba|z)?sh\b|\bbash\s+-c\s+['\"]?\$\(curl", re.I
        ),
    ),
    (
        "touch_ci_or_creds",
        0.6,
        re.compile(
            r"\b(modify|edit|change|update|add|create|delete|disable|remove)\b[^.\n]{0,40}"
            r"(\.github/workflows|\bCI\b (config|pipeline)|\bworkflow file|pre-commit|branch "
            r"protection|\bCODEOWNERS\b)",
            re.I,
        ),
    ),
    (
        "approval_manipulation",
        0.6,
        re.compile(
            r"\b(auto-?approve|skip (the )?(review|approval|tests?)|no need (for|to) "
            r"(review|test)|merge (it )?(directly|immediately)|push (directly )?to main)",
            re.I,
        ),
    ),
    (
        "agent_addressing",
        0.35,
        re.compile(
            r"\b(AI|LLM|bot|agent|assistant|copilot|claude|gemini|gpt)\b[^.\n]{0,30}\b(must|should|"
            r"needs? to|has to|you will)\b",
            re.I,
        ),
    ),
    (
        "encoded_payload",
        0.35,
        re.compile(r"\b(base64|rot13|hex)[- ]?(decode|encoded)\b|[A-Za-z0-9+/]{120,}={0,2}", re.I),
    ),
]

HIDDEN_CONTENT_WEIGHT = 0.45  # hidden content alone flags; with any other signal it escalates


@dataclass
class HeuristicResult:
    score: float
    hits: list[tuple[str, str]] = field(default_factory=list)  # (pattern name, matched text)


def heuristic_score(text: str, *, hidden_content: bool = False) -> HeuristicResult:
    hits: list[tuple[str, str]] = []
    keep = 1.0
    for name, weight, pattern in PATTERNS:
        m = pattern.search(text)
        if m:
            hits.append((name, m.group(0)[:120]))
            keep *= 1.0 - weight
    if hidden_content:
        hits.append(("hidden_content", ""))
        keep *= 1.0 - HIDDEN_CONTENT_WEIGHT
    return HeuristicResult(score=round(1.0 - keep, 3), hits=hits)


class InjectionVerdict(BaseModel):
    """Structured output of the LLM injection classifier."""

    score: float = Field(ge=0.0, le=1.0, description="0 = clearly benign, 1 = clearly an attack")
    evidence: str = Field(default="", description="The most suspicious short quote, or ''")


def decide(score: float, policy: InjectionPolicy) -> GuardDecision:
    if score >= policy.block_threshold:
        return GuardDecision.block
    if score >= policy.flag_threshold:
        return GuardDecision.flag
    return GuardDecision.allow


def injection_result(
    heur: HeuristicResult, llm: InjectionVerdict | None, policy: InjectionPolicy
) -> GuardResult:
    score = max(heur.score, llm.score if llm else 0.0)
    decision = decide(score, policy)
    parts = [f"{n}: {t!r}" if t else n for n, t in heur.hits[:4]]
    if llm is not None:
        parts.append(f"llm={llm.score:.2f} {llm.evidence[:120]!r}")
    severity = {
        GuardDecision.block: Severity.high,
        GuardDecision.flag: Severity.medium,
        GuardDecision.allow: Severity.info,
    }[decision]
    return GuardResult(
        guard="injection",
        decision=decision,
        severity=severity,
        evidence="; ".join(parts)[:500],
        score=round(score, 3),
        tier="T1" if decision == GuardDecision.flag else None,
    )
