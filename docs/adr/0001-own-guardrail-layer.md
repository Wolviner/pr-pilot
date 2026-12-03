# ADR 0001: Build a thin guardrail layer of our own

- Status: accepted
- Date: 2026-12-03

## Context

The agent reads untrusted text (issues, comments, repo files), runs model-written code, and can publish to GitHub. It needs input screening, scope checks, least privilege, diff policy, limits, output scanning and a human approval gate (spec section 7). Two frameworks were considered: NeMo Guardrails and Guardrails AI.

## Decision

Build a small layer in `src/issue_to_pr/guardrails/`, driven by one file, `configs/policy.yaml`:

- Every guard is plain Python returning a typed `GuardResult(guard, decision, severity, evidence, score, tier)`. `PolicyEngine` is the single entry point the graph calls.
- Guards that matter for safety are **code, not prompts**. Prompts only add the delimiting layer: tool sets, protected paths, the diff budget, test-tampering rules, limits, approval validation and the diff-hash re-check all live in code.
- `sandbox-mcp` re-implements the path, command, budget and tampering checks from the same YAML in `server_policy.py`. If one implementation has a bug, the other still holds.
- LLM-based checks (the injection classifier, the scope router, the grounding judge) are cheap structured-output calls that can only **raise** a risk, never lower a deterministic one. For example, the injection score is `max(heuristic, llm)`.

## Consequences

- Full control and easy testing. Every guard has unit tests and at least one graph-level test, and the policy hash is recorded on every trace.
- No extra runtime, DSL or framework upgrade path to manage. Behaviour is easy to explain line by line.
- We own maintenance of the heuristics: injection patterns, PII regexes. The red-team suite (M7) and the false-block rate on the benchmark (M8) keep them honest.
- If requirements grow (for example many languages or custom moderation models), a framework can be put behind `PolicyEngine` without changing the graph.
