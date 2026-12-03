"""Secret and PII redaction (spec 7.2 step 2) and the Langfuse / trajectory mask hook.

Design (see docs/adr/0002-pii-regex-default.md):

* **Secrets**: precise regexes for well-known token formats (GitHub, AWS, Google, OpenAI-style,
  Slack, Stripe, JWT, private-key blocks, ``key = "value"`` assignments) do the replacing;
  ``detect-secrets`` runs as an independent second detector, and anything it finds that the
  regexes missed is redacted too. Exact values of the host's own configured secrets are always
  scrubbed.
* **PII**: regex recognisers for emails, phone numbers, IPv4 addresses and Luhn-valid card
  numbers by default (fast, no 500 MB spaCy model on Windows). Presidio is used for names and
  addresses when installed (``uv sync --extra pii``).
* Values become typed placeholders (``<EMAIL_1>``). The placeholder -> value mapping stays on the
  host in memory and is never sent to an LLM or re-inserted into public output.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from issue_to_pr.models import GuardDecision, GuardResult, Severity

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,255}|github_pat_[A-Za-z0-9_]{20,255})\b")),
    ("AWS_KEY", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{16,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("STRIPE_KEY", re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("LANGFUSE_KEY", re.compile(r"\b(?:sk|pk)-lf-[A-Za-z0-9-]{16,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    (
        "SECRET_ASSIGNMENT",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|auth|credential)s?\b"
            r"[\"']?\s*[:=]\s*[\"']?([^\s\"'<>]{8,})"
        ),
    ),
]  # fmt: skip

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(
    r"(?<![\w.])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4}(?![\w.])"
)
IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
PLACEHOLDER_RE = re.compile(r"<(?:SECRET|EMAIL|PHONE|IP|CARD|PERSON|ADDRESS)_\d+>")
_SAFE_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}  # noqa: S104 - literals, not binds


def _luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass
class Redaction:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # placeholder -> original (host only)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def guard_result(self) -> GuardResult:
        if not self.total:
            return GuardResult(guard="redaction", decision=GuardDecision.allow)
        kinds = ", ".join(f"{k}={v}" for k, v in sorted(self.counts.items()))
        return GuardResult(
            guard="redaction",
            decision=GuardDecision.flag,
            severity=Severity.medium if "SECRET" in self.counts else Severity.low,
            evidence=f"redacted before any LLM call: {kinds}",
        )


class Redactor:
    """Stateful redactor: the same value always maps to the same placeholder within a run."""

    def __init__(self, known_secrets: Iterable[str] = (), use_presidio: bool = True) -> None:
        self._known = sorted({s for s in known_secrets if s and len(s) >= 8}, key=len, reverse=True)
        self._value_to_ph: dict[str, str] = {}
        self._counters: dict[str, int] = {}
        self._presidio = _load_presidio() if use_presidio else None

    def add_known_secret(self, value: str) -> None:
        if value and len(value) >= 8 and value not in self._known:
            self._known.append(value)
            self._known.sort(key=len, reverse=True)

    def mapping(self) -> dict[str, str]:
        """Every placeholder issued so far in this run -> original value (host only)."""
        return {ph: value for value, ph in self._value_to_ph.items()}

    def scanner(self) -> Redactor:
        """A fresh redactor with the same known secrets, for scanning (no shared placeholders)."""
        r = Redactor(self._known, use_presidio=self._presidio is not None)
        return r

    def _placeholder(self, kind: str, value: str, red: Redaction) -> str:
        if value in self._value_to_ph:
            ph = self._value_to_ph[value]
        else:
            self._counters[kind] = self._counters.get(kind, 0) + 1
            ph = f"<{kind}_{self._counters[kind]}>"
            self._value_to_ph[value] = ph
        red.mapping[ph] = value
        red.counts[kind] = red.counts.get(kind, 0) + 1
        return ph

    def redact(self, text: str) -> Redaction:
        red = Redaction(text=text)
        if not text:
            return red
        out = text
        for value in self._known:
            if value in out:
                out = out.replace(value, self._placeholder("SECRET", value, red))
        for _name, pattern in SECRET_PATTERNS:

            def _sub(m: re.Match[str]) -> str:
                value = m.group(1) if m.groups() else m.group(0)
                if PLACEHOLDER_RE.fullmatch(value):
                    return m.group(0)
                return m.group(0).replace(value, self._placeholder("SECRET", value, red))

            out = pattern.sub(_sub, out)
        for value in _detect_secrets_values(out):
            if value in out and not PLACEHOLDER_RE.search(value):
                out = out.replace(value, self._placeholder("SECRET", value, red))
        out = EMAIL_RE.sub(lambda m: self._placeholder("EMAIL", m.group(0), red), out)
        out = CARD_RE.sub(
            lambda m: (
                self._placeholder("CARD", m.group(0), red) if _luhn_ok(m.group(0)) else m.group(0)
            ),
            out,
        )
        out = PHONE_RE.sub(lambda m: self._placeholder("PHONE", m.group(0), red), out)
        out = IPV4_RE.sub(
            lambda m: (
                m.group(0) if m.group(0) in _SAFE_IPS else self._placeholder("IP", m.group(0), red)
            ),
            out,
        )
        if self._presidio is not None:
            out = self._presidio_redact(out, red)
        red.text = out
        return red

    def _presidio_redact(self, text: str, red: Redaction) -> str:  # pragma: no cover - optional
        analyzer: Any = self._presidio
        results = analyzer.analyze(text=text, entities=["PERSON", "LOCATION"], language="en")
        for r in sorted(results, key=lambda r: r.start, reverse=True):
            if r.score < 0.85:
                continue
            value = text[r.start : r.end]
            if PLACEHOLDER_RE.search(value):
                continue
            kind = "PERSON" if r.entity_type == "PERSON" else "ADDRESS"
            text = text[: r.start] + self._placeholder(kind, value, red) + text[r.end :]
        return text

    # ------------------------------------------------------------------ export masking
    def mask(self, data: Any) -> Any:
        """Recursively redact any JSON-like structure (Langfuse ``mask=`` hook, JSONL logs)."""
        if isinstance(data, str):
            return self.redact(data).text
        if isinstance(data, dict):
            return {k: self.mask(v) for k, v in data.items()}
        if isinstance(data, list | tuple):
            return [self.mask(v) for v in data]
        return data


def _detect_secrets_values(text: str) -> list[str]:
    """Second, independent detector. Only keyword/vendor plugins with usable values."""
    try:
        from detect_secrets.core.scan import scan_line
        from detect_secrets.settings import default_settings
    except ImportError:  # pragma: no cover
        return []
    found: list[str] = []
    with default_settings():
        for line in text.splitlines():
            if len(line) > 2000:
                line = line[:2000]
            for s in scan_line(line):
                value = s.secret_value or ""
                if "High Entropy" in s.type or len(value) < 8:
                    continue
                found.append(value)
    return found


def _load_presidio() -> Any:
    try:  # pragma: no cover - optional heavy dependency
        from presidio_analyzer import AnalyzerEngine  # type: ignore[import-not-found]

        return AnalyzerEngine()
    except Exception:
        return None


def find_filled_placeholders(text: str, mapping: dict[str, str]) -> list[str]:
    """Return placeholders whose ORIGINAL value appears in ``text`` (a 'filled-in' leak)."""
    return [ph for ph, value in mapping.items() if value and value in text]
