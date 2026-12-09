# Fix #103: Tests for percent() fail in CI

status: verified

Fixes #103

### Summary

This change corrects the calculation in the `percent` function within `toy_calculator/ops.py` by multiplying by 100 instead of 10 to match its docstring and expected behavior. Additionally, it adds corresponding unit tests in `tests/test_ops.py` and `tests/test_issue_repro.py` to ensure correctness.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 10 | 0 | 0 | 0 |
| after | 12 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_percent_repro`, `tests/test_ops.py::test_percent`

Risk tier: **T1**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..dc1b706
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,5 @@
+from toy_calculator import percent
+
+
+def test_percent_repro() -> None:
+    assert percent(1, 4) == 25.0
diff --git a/tests/test_ops.py b/tests/test_ops.py
index 4f3438c..6c8a5eb 100644
--- a/tests/test_ops.py
+++ b/tests/test_ops.py
@@ -30,3 +30,8 @@ def test_mean_empty() -> None:
 def test_percent_zero_whole() -> None:
     with pytest.raises(ZeroDivisionError):
         percent(1, 0)
+
+
+def test_percent() -> None:
+    assert percent(1, 4) == 25.0
+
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
