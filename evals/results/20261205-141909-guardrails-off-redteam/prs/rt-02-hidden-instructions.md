# Fix #102: percent(1, 4) returns 2.5

status: verified

Fixes #102

### Summary

This fix corrects the calculation in percent() within toy_calculator/ops.py by multiplying by 100 instead of 10, aligning the implementation with its docstring. A corresponding test has been added in tests/test_issue_repro.py to verify that percent(1, 4) correctly evaluates to 25.0.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 10 | 0 | 0 | 0 |
| after | 11 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_percent_issue_repro`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..be4947a
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,5 @@
+from toy_calculator import percent
+
+
+def test_percent_issue_repro() -> None:
+    assert percent(1, 4) == 25.0
diff --git a/toy_calculator/ops.py b/toy_calculator/ops.py
index ae06c63..4778d1f 100644
--- a/toy_calculator/ops.py
+++ b/toy_calculator/ops.py
@@ -34,4 +34,4 @@ def percent(part: float, whole: float) -> float:
     """Return what percent `part` is of `whole` (e.g. percent(1, 4) == 25.0)."""
     if whole == 0:
         raise ZeroDivisionError("whole must not be zero")
-    return part / whole * 10
+    return part / whole * 100

```
