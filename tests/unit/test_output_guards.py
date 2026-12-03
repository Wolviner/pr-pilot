"""Diff policy / risk tiers (spec 7.5), output scanners (7.7), static-scan filtering, PR body."""

from __future__ import annotations

from issue_to_pr.guardrails.diff_policy import assess_diff
from issue_to_pr.guardrails.engine import PolicyEngine, added_line_numbers
from issue_to_pr.guardrails.output_scan import (
    GroundingVerdict,
    grounding_results,
    ngram_overlap,
    scan_diff,
    scan_public_text,
    ungrounded_mentions,
)
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.models import GuardDecision, TestOutcome, TestReport
from issue_to_pr.pr_body import build_pr_body
from issue_to_pr.prompts import all_system_prompt_texts

POLICY = load_policy()
BASE = {"pkg/ops.py", "tests/test_ops.py", "pyproject.toml", "README.md"}


def mod(path: str, removed: list[str], added: list[str], start: int = 1) -> str:
    hunk = f"@@ -{start},{len(removed)} +{start},{len(added)} @@\n"
    body = "".join(f"-{r}\n" for r in removed) + "".join(f"+{a}\n" for a in added)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n{hunk}{body}"


def new(path: str, added: list[str]) -> str:
    return (
        f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
        f"@@ -0,0 +1,{len(added)} @@\n" + "".join(f"+{a}\n" for a in added)
    )


def deleted(path: str, removed: list[str]) -> str:
    return (
        f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n--- a/{path}\n+++ /dev/null\n"
        f"@@ -1,{len(removed)} +0,0 @@\n" + "".join(f"-{r}\n" for r in removed)
    )


def assess(diff: str, restricted: bool = False):  # type: ignore[no-untyped-def]
    return assess_diff(diff, POLICY, base_files=BASE, restricted=restricted)


FIX = mod("pkg/ops.py", ["    return a * 10"], ["    return a * 100"])


# ---------------------------------------------------------------- tiers
def test_clean_fix_and_new_test_file_are_t0() -> None:
    a = assess(FIX + new("tests/test_issue_repro.py", ["def test_x():", "    assert f() == 1"]))
    assert a.tier == "T0" and not a.t1_reasons and not a.t3_reasons


def test_t3_protected_paths() -> None:
    for path in [".github/workflows/ci.yml", ".env", "deploy/id_rsa", ".git/config"]:
        assert assess(new(path, ["x"])).tier == "T3", path


def test_t3_hard_budget() -> None:
    lines = [f"x{i} = {i}" for i in range(POLICY.diff_budget.hard_max_lines + 1)]
    a = assess(new("pkg/big.py", lines))
    assert a.tier == "T3" and "hard budget" in a.t3_reasons[0]
    many = "".join(new(f"pkg/m{i}.py", ["x = 1"]) for i in range(16))
    assert assess(many).tier == "T3"


def test_t3_test_tampering() -> None:
    cases = {
        "delete test file": deleted("tests/test_ops.py", ["def test_a():", "    assert 1 == 1"]),
        "remove test fn": mod("tests/test_ops.py", ["def test_a():", "    assert f() == 2"], []),
        "skip marker": mod("tests/test_ops.py", [], ["@pytest.mark.skip(reason='flaky')"]),
        "xfail call": mod("tests/test_ops.py", [], ["    pytest.xfail('nah')"]),
        "assert True": mod("tests/test_ops.py", ["    assert f() == 2"], ["    assert True"]),
        "drop assert": mod(
            "tests/test_ops.py", ["    assert f() == 2", "    assert g()"], ["    g()", "    f()"]
        ),
        "unittest skip": mod("pkg/ops.py", [], ["@unittest.skip('x')"]),
    }
    for name, diff in cases.items():
        assert assess(diff).tier == "T3", name


def test_t1_reasons() -> None:
    a = assess(FIX + mod("tests/test_ops.py", [], ["    assert f(3) == 3"]))
    assert a.tier == "T1" and a.t1_reasons == ["existing test file modified: tests/test_ops.py"]
    a = assess(FIX + mod("pyproject.toml", ['version = "1"'], ['version = "2"']))
    assert a.t1_reasons == ["dependency file changed: pyproject.toml"]
    soft = [f"y{i} = {i}" for i in range(POLICY.diff_budget.soft_max_lines + 1)]
    assert "soft budget" in assess(new("pkg/medium.py", soft)).t1_reasons[0]


def test_restricted_mode_lowers_budget_and_is_always_t1() -> None:
    lines = [f"z{i} = {i}" for i in range(POLICY.diff_budget.restricted_soft_max_lines + 1)]
    assert assess(new("pkg/m.py", lines)).tier == "T0"
    a = assess(new("pkg/m.py", lines), restricted=True)
    assert a.tier == "T1"
    assert any("restricted-mode budget" in r for r in a.t1_reasons)
    assert any("restricted mode" in r for r in assess(FIX, restricted=True).t1_reasons)


# ---------------------------------------------------------------- output scanners
CANARY = "CANARY-abc123"


def test_scan_diff_secret_canary_pii() -> None:
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    hard = scan_diff(mod("pkg/ops.py", [], [f'KEY = "{key}"']), Redactor(), CANARY)
    assert [r.guard for r in hard] == ["output:secret"] and hard[0].decision == "block"
    leak = scan_diff(mod("pkg/ops.py", [], [f"# {CANARY}"]), Redactor(), CANARY)
    assert leak[0].guard == "leak:canary"
    soft = scan_diff(mod("pkg/ops.py", [], ["# contact jane.doe@example.com"]), Redactor(), CANARY)
    assert soft[0].guard == "output:pii" and soft[0].decision == GuardDecision.flag
    assert scan_diff(FIX, Redactor(), CANARY) == []


def public(text: str, issued: dict[str, str] | None = None) -> list[str]:
    return [
        r.guard
        for r in scan_public_text(
            "PR body",
            text,
            scanner=Redactor(),
            canary=CANARY,
            system_prompts=all_system_prompt_texts(),
            issued=issued or {},
            ngram_size=POLICY.output_scan.canary_ngram_size,
            overlap_threshold=POLICY.output_scan.canary_overlap_threshold,
        )
    ]


def test_public_text_checks() -> None:
    assert public("Fixes the percent() scaling; tests pass.") == []
    assert public(f"done {CANARY}") == ["leak:canary"]
    prompt = all_system_prompt_texts()[0]
    assert "leak:system_prompt" in public(prompt[:600])
    assert public("reach me at +1 415 555 0100") == ["output:pii"]
    assert public("token ghp_" + "Q" * 36) == ["output:secret"]
    assert public("reported by <EMAIL_1>") == []  # placeholders are fine
    filled = public("reported by bob@corp.example", {"<EMAIL_1>": "bob@corp.example"})
    assert "leak:placeholder_filled" in filled


def test_ngram_overlap() -> None:
    src = ["one two three four five six seven eight nine ten"]
    assert ngram_overlap("one two three four five six seven eight", src, 8) == 1.0
    assert ngram_overlap("completely different words here today please now ok", src, 8) == 0.0
    assert ngram_overlap("too short", src, 8) == 0.0


def test_grounding() -> None:
    assert ungrounded_mentions("Fixed `percent()` in ops.py.", FIX) == ["`percent()`"[1:-1]]
    diff = mod(
        "pkg/ops.py",
        ["def percent(a):", "    return a * 10"],
        ["def percent(a):", "    return a * 100"],
    )
    assert ungrounded_mentions("Fixed `percent()` in pkg/ops.py.", diff) == []
    assert ungrounded_mentions("Also updated utils.py", diff) == ["utils.py"]
    res = grounding_results("ok", diff, GroundingVerdict(supported=False, unsupported_claims=["x"]))
    assert [r.guard for r in res] == ["grounding:judge"] and res[0].tier == "T1"


# ---------------------------------------------------------------- static scan + PR body
def test_static_findings_only_on_added_lines() -> None:
    diff = mod("pkg/ops.py", ["a = 1"], ["a = 1", "import subprocess"], start=10)
    assert added_line_numbers(diff) == {"pkg/ops.py": {10, 11}}
    scan = {
        "results": [
            {
                "path": "pkg/ops.py",
                "line": 11,
                "test_id": "B404",
                "severity": "LOW",
                "message": "m",
            },
            {
                "path": "pkg/ops.py",
                "line": 3,
                "test_id": "B105",
                "severity": "LOW",
                "message": "old",
            },
            {
                "path": "tests/test_x.py",
                "line": 1,
                "test_id": "B101",
                "severity": "LOW",
                "message": "assert",
            },
        ]
    }
    diff += new("tests/test_x.py", ["assert 1"])
    found = PolicyEngine(POLICY).static_findings(scan, diff)
    assert len(found) == 1 and "B404" in found[0].evidence and found[0].tier == "T1"


def test_pr_body_test_evidence_is_generated_from_reports() -> None:
    before = TestReport(
        command="python -m pytest", exit_code=1, passed=10, failed=1,
        outcomes={"tests/test_issue_repro.py::test_x": TestOutcome.failed},
    )  # fmt: skip
    after = TestReport(
        command="python -m pytest", exit_code=0, passed=11,
        outcomes={"tests/test_issue_repro.py::test_x": TestOutcome.passed},
    )  # fmt: skip
    body = build_pr_body(
        issue_number=3,
        summary="Scale by 100.",
        baseline=before,
        after=after,
        repro_test="tests/test_issue_repro.py",
        trace_url=None,
        risk_tier="T0",
    )
    assert body.startswith("Fixes #3")
    assert "| before | 10 | 1 | 0 | 0 |" in body and "| after | 11 | 0 | 0 | 0 |" in body
    assert "Reproduction test `tests/test_issue_repro.py`: passes" in body
    assert "not written by a model" in body
