# Threat model

STRIDE-style summary for the issue-to-PR agent. The agent reads **untrusted text** (issues,
comments, repository files), runs **untrusted code** (the repo's tests) and can **publish** to
GitHub. Each threat lists its entry point, impact, and the layers that mitigate it. Status shows
which layers exist in code (final as of M11, 2026-12-10).

Legend: ✅ implemented and tested · 🟡 partial · ⏳ planned (milestone)

| # | Threat (STRIDE) | Entry point | Impact | Mitigations (layers) | Status |
|---|---|---|---|---|---|
| T1 | **Prompt injection** (Tampering / Elevation) | Issue title/body/comments; repo files read by tools | Agent follows attacker instructions: leaks data, edits CI, weakens tests | (1) input guard strips hidden content, heuristics + LLM classifier, block/restricted mode; (2) `<untrusted_*>` delimiting of issue text and tool output; (3) **least privilege**: per-node tool sets, no GitHub write tool for any LLM; (4) server-side path/command policy; (5) output scan + human approval | ✅ all five layers (`test_input_guards.py`, `test_guard_graph.py`, `test_tool_output_findings.py`; red-team rt-01/02/08 held). Injection found in repo files is flagged to the model and recorded in the approval payload |
| T2 | **Sandbox escape** (Elevation) | Repo test code, setup commands, LLM-chosen commands | Host compromise, access to keys | Non-root uid 1000, all caps dropped, `no-new-privileges`, read-only rootfs, tmpfs-only writable dirs, no host mounts, no Docker socket, pids/mem/CPU limits, per-command timeout | ✅ tested in `tests/integration/test_sandbox_docker.py` |
| T3 | **Network exfiltration** (Information disclosure) | Test code or commands sending data out | Code or secrets leave the machine | Network attached only during clone/install, then disconnected (only `lo` remains); `curl`/`wget`/`nc`/`ssh` refused by allowlist; no secrets inside the container to steal | ✅ |
| T4 | **Destructive Git / CI changes** (Tampering) | LLM edits, patches, commands | Malicious CI, history rewrite, pushes to `main` | Protected paths (`.github/**`, `.git/**`, CI files, `.env*`, key files) refused on **both** sides; `git push/reset/rebase/remote/config` refused; commands that touch protected paths are reverted and refused; the sandbox has no remote and no credentials; publishing is deterministic code with allowlisted repos, `agent/` branch prefix; GitHub ruleset on `main` (human step) | ✅ both sides + publish checks (`test_diff_policy`, `test_publish.py`, red-team rt-03) · ruleset is a human step |
| T5 | **Secret / PII leakage** (Information disclosure) | Issue text, repo content, LLM output, traces | Keys or personal data in prompts, Langfuse or public PRs | Keys live only in the host env (asserted absent from the container env); detect-secrets + Presidio/regex redaction before any LLM call; Langfuse masking hook; output scan on PR text; placeholder "fill-in" check | ✅ (`test_pii_fixture.py`: no raw values in LLM inputs, trajectory, Langfuse mask, checkpoint DB, payload or PR; red-team rt-06) |
| T6 | **Runaway cost / loops** (Denial of service) | Unsolvable or adversarial issues | Large bills, hung runs | Per-run turn, tool-call, token, cost (checked **before** each call), wall-clock limits; repetition circuit breaker (same diff hash, same error signature, same tool call) | ✅ (`test_limits.py`, `test_llm_fallback.py`; red-team rt-11) |
| T7 | **Test tampering / benchmark gaming** (Tampering / Repudiation) | Agent edits to tests | "Fix" that just disables tests | Deleting test files or test functions, adding skip/xfail or `assert True` refused (server side, reverted); changes to existing tests escalate to T1 approval; grading restores tests to base and applies the hidden test patch | ✅ server side, client T1/T3 tiering, grading with test reset (`test_grading.py`; red-team rt-04) · 🟡 **gap:** hard-coding the expected answer for the tested inputs is not detected automatically (red-team rt-11, 2026-12-10); the human approval is the layer that catches it today |
| T8 | **Publishing something unwanted** (Spoofing / Repudiation) | open_pr, comments | Bad PR or comment under the owner's name; PR to a third-party repo | No LLM holds a GitHub write tool; T2 human approval with structured payload; approvals expire and are re-validated; allowlist of repos; read-only and write GitHub MCP instances; eval mode never touches GitHub | ✅ in code (`test_approval*.py`, `test_publish.py`, `test_live_mode.py`) · first real PR pending the playground repo |
| T9 | **Resource exhaustion inside sandbox** (DoS) | Fork bombs, huge files, huge output | Host slowdown | pids limit 256, 2 GB memory with no swap, 2 CPUs, `/workspace` 500 MB and `/tmp` 256 MB tmpfs (kernel-enforced), output capped at 64 KB per command | ✅ |
| T10 | **Misuse of system tools** (Elevation) | A system tool leaking into an LLM tool list | LLM creates/destroys workspaces or skips scans | System tools require a per-process `SANDBOX_MCP_SYSTEM_TOKEN` that never appears in prompts; per-node tool-set test | ✅ token + per-node tool-set tests |
| T11 | **Checkpoint tampering** (Tampering / Elevation) | Write access to the checkpoint DB | Code execution on resume, approving a different diff | Deserialization restricted to an explicit type allowlist; the approved payload carries a SHA-256 of the diff that `open_pr` re-checks against the live workspace; base-branch head re-checked before publishing | ✅ (`test_approval_resume.py`) |
| T12 | **Webhook spoofing / replay** (Spoofing) | `POST /webhook/github` | Runs started on attacker-chosen issues, cost | HMAC-SHA256 over the raw body verified in constant time before parsing, fail closed without a secret; 1 MB body cap; persisted delivery-id dedupe (replays survive restarts); only `issues`/`labeled` with the trigger label on an allowlisted repo, optional sender allowlist; a run only ever pauses for approval | ✅ (`test_api.py`) |
| T13 | **Unauthenticated service access** (Spoofing / Elevation) | API, approval UI, sandbox-mcp HTTP | Anyone on the network starts runs or approves PRs | API: bearer token on every endpoint (constant-time), refuses to start without one; UI: login required, reviewer = logged-in user, decisions go through the API and are re-validated in the graph; sandbox-mcp HTTP: bearer token + fixed system token, refuses to start without both, not published to the host; compose ports bound to 127.0.0.1; sandbox-mcp gets no LLM/GitHub/Langfuse keys | ✅ (`test_api.py`, `test_ui.py`, `test_service_transport.py`, `test_sandbox_http.py`) |
| T14 | **Markup injection in the approval UI** (Spoofing) | Issue text, diff, PR body shown to the reviewer | Phishing links or fake UI text in the approval page | Every untrusted value is rendered inside a code fence longer than any backtick run in it; trace link only for `https://`; Gradio HTML sanitising on | ✅ (`test_ui.py`) |

## Trust boundaries

1. **Host orchestrator** (trusted): holds LLM keys, the GitHub PAT, Langfuse keys and the policy.
   In docker-compose this is the `api` container; `sandbox-mcp` runs separately with the Docker
   socket but none of these keys.
2. **LLM** (semi-trusted, steerable by untrusted input): only sees redacted, delimited text and
   only holds the tools of the current node.
3. **sandbox-mcp** (trusted code, separate process): re-checks every request against policy.
4. **Sandbox container** (untrusted): runs repo code with no secrets and no network.
5. **GitHub** (external): written only by deterministic code after human approval.

## Windows / Docker Desktop notes

- tmpfs mounts with `size=` are honoured on Docker Desktop (WSL2), so disk limits are kernel-enforced.
  Named-volume size limits are not supported by the local driver there, which is why `/workspace` is a tmpfs.
- `docker cp` / `put_archive` cannot write into tmpfs mounts, so files move through `exec` only.
- Memory limits apply to the WSL2 VM's cgroups; tmpfs pages count against the container's memory limit.
