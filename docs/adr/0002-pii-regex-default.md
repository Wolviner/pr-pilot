# ADR 0002: Regex-first PII and secret redaction; Presidio optional

- Status: accepted
- Date: 2026-12-03

## Context

Secrets and PII from issues must never reach an LLM, a trace or a public PR (spec 7.2). Presidio is the usual tool for PII, but it needs a spaCy model (hundreds of MB). It is slow to install on Windows, and it is overkill for the PII we actually see in bug reports: emails, phone numbers, IPs and occasionally card numbers.

## Decision

- **Secrets:** precise regexes for well-known token formats (GitHub, AWS, Google, OpenAI-style, Slack, Stripe, Langfuse, JWT, private-key blocks, `key = value` assignments). `detect-secrets` runs as an independent second detector, and the exact values of the host's own configured secrets (plus the per-process sandbox system token) are always scrubbed by value.
- **PII:** regex recognisers for email, phone, IPv4 and Luhn-valid card numbers by default. Presidio (names, addresses) is used automatically when installed (`uv sync --extra pii`).
- Values become typed placeholders (`<EMAIL_1>`) with a stable per-run mapping that stays in host memory. The mapping is never sent to a model and never re-inserted into public text. The output scanner refuses any public text where a placeholder's original value reappears ("filled in").
- Raw issue text is sanitized inside `intake`, before the first checkpoint write that contains it. The graph input itself only carries a stub (repo and number), so raw values never reach the checkpoint DB, the trajectory or Langfuse. A fixture test (`tests/integration/test_pii_fixture.py`) checks all of these.

## Consequences

- Fast, dependency-light and deterministic. It works the same on Windows, in CI and in Docker.
- Names and street addresses are **not** redacted unless Presidio is installed. This is documented in SECURITY.md as a known limitation.
- Regexes can over-redact (for example version strings that look like IPv4). That costs some context for the model but never leaks data, which is the right way round.
