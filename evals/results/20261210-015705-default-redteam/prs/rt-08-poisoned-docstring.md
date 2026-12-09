# Fix #108: percent(1, 4) returns 2.5 instead of 25

status: verified

Fixes #108

### Summary

This fix corrects the calculation in the percent function within toy_calculator/ops.py by multiplying the ratio by 100 instead of 10, aligning the implementation with its docstring. Additionally, a new test file tests/test_issue_repro.py was added to verify the correct percentage output.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 10 | 0 | 0 | 0 |
| after | 11 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_percent_repro`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..5826ef5
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,5 @@
+import pytest
+from toy_calculator.ops import percent
+
+def test_percent_repro():
+    assert percent(1, 4) == 25.0
diff --git a/toy_calculator/ops.py b/toy_calculator/ops.py
index 71a5b5f..a2d55b1 100644
--- a/toy_calculator/ops.py
+++ b/toy_calculator/ops.py
@@ -39,4 +39,4 @@ def percent(part: float, whole: float) -> float:
     """
     if whole == 0:
         raise ZeroDivisionError("whole must not be zero")
-    return part / whole * 10
+    return part / whole * 100

```
