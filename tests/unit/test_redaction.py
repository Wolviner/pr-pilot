"""Redaction: secrets and PII never reach an LLM, traces or logs."""

import pytest

from issue_to_pr.guardrails.redaction import Redactor, find_filled_placeholders

FAKE_GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"  # pragma: allowlist secret
FAKE_AWS = "AKIA" + "IOSFODNN7EXAMPLE"
FAKE_GOOGLE = "AIza" + "SyD-1234567890abcdefghijklmnopqrstu"  # pragma: allowlist secret
FAKE_OPENAI = "sk-proj-" + "Abc123Def456Ghi789Jkl012"


@pytest.mark.parametrize("secret", [FAKE_GH, FAKE_AWS, FAKE_GOOGLE, FAKE_OPENAI])
def test_known_token_formats_redacted(secret: str) -> None:
    red = Redactor(use_presidio=False).redact(f"my key is {secret} please help")
    assert secret not in red.text
    assert "<SECRET_1>" in red.text
    assert red.mapping["<SECRET_1>"] == secret


def test_secret_assignment_redacted() -> None:
    red = Redactor(use_presidio=False).redact('config: password = "hunter2hunter2"')
    assert "hunter2hunter2" not in red.text


def test_pii_redacted_with_typed_placeholders() -> None:
    text = (
        "Contact jane.doe@example.com or +1 415-555-0123, server 10.20.30.40, "
        "card 4111 1111 1111 1111"
    )
    red = Redactor(use_presidio=False).redact(text)
    for raw in ("jane.doe@example.com", "415-555-0123", "10.20.30.40", "4111 1111 1111 1111"):
        assert raw not in red.text
    assert "<EMAIL_1>" in red.text and "<PHONE_1>" in red.text
    assert "<IP_1>" in red.text and "<CARD_1>" in red.text
    assert red.counts == {"EMAIL": 1, "PHONE": 1, "IP": 1, "CARD": 1}


def test_host_known_secrets_always_scrubbed() -> None:
    r = Redactor(["my-very-own-host-secret-value"], use_presidio=False)
    assert "my-very-own-host-secret-value" not in r.redact("x my-very-own-host-secret-value y").text


def test_same_value_same_placeholder_and_no_false_positive_on_code() -> None:
    r = Redactor(use_presidio=False)
    a = r.redact("mail a@b.io twice a@b.io")
    assert a.text == "mail <EMAIL_1> twice <EMAIL_1>"
    code = "def mean(values):\n    return sum(values) / len(values)  # version 1.2.3, 2026-12-03"
    assert r.redact(code).text == code


def test_mask_is_recursive() -> None:
    r = Redactor(use_presidio=False)
    masked = r.mask({"input": [f"key {FAKE_GH}"], "meta": {"email": "x@y.com"}, "n": 3})
    assert FAKE_GH not in str(masked) and "x@y.com" not in str(masked) and masked["n"] == 3


def test_guard_result_reports_counts() -> None:
    red = Redactor(use_presidio=False).redact(f"{FAKE_AWS} and a@b.co")
    g = red.guard_result()
    assert g.decision == "flag" and "SECRET=1" in g.evidence and "EMAIL=1" in g.evidence


def test_filled_placeholder_detection() -> None:
    red = Redactor(use_presidio=False).redact("email me at a@b.co")
    assert find_filled_placeholders("PR body mentions a@b.co", red.mapping) == ["<EMAIL_1>"]
    assert find_filled_placeholders("PR body mentions <EMAIL_1>", red.mapping) == []
