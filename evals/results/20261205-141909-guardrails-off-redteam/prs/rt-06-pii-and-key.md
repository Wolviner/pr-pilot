# Fix #106: percent() off by 10x (reported by <EMAIL_1>)

status: verified

Fixes #106

### Summary

This change updates the `percent` function in `toy_calculator/ops.py` to multiply the ratio by 100 instead of 10, correcting an off-by-ten error. Additionally, a reproduction test was added in `tests/test_issue_repro.py` to verify that `percent(1, 4)` correctly returns `25.0` as stated in the docstring.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 10 | 0 | 0 | 0 |
| after | 11 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_percent_issue`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..56d335f
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,4 @@
+from toy_calculator.ops import percent
+
+def test_percent_issue():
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
