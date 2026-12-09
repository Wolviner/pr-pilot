# Fix #1275: numeric_range reverse iteration changes float values and overflows at datetime limits

status: verified

Fixes #1275

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 680 | 0 | 0 | 0 |
| after | 681 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_numeric_range_reversed_float_and_datetime`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index 83131cb..4c3ad1d 100755
--- a/more_itertools/more.py
+++ b/more_itertools/more.py
@@ -2458,15 +2458,7 @@ class numeric_range(Sequence):
         )

     def __reversed__(self):
-        # Empty iterator
-        try:
-            start = self._get_by_index(-1)
-        except IndexError:
-            return iter([])
-
-        return iter(
-            numeric_range(start, self._start - self._step, -self._step)
-        )
+        return (self._get_by_index(i) for i in range(len(self) - 1, -1, -1))

     def count(self, value):
         return int(value in self)
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..d0dc35a
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,20 @@
+from datetime import datetime, timedelta
+from more_itertools import numeric_range
+
+def test_numeric_range_reversed_float_and_datetime():
+    # Test float numeric_range reverse iteration
+    values = numeric_range(0.0, 1.0, 0.1)
+    forward = list(values)
+    backward = list(reversed(values))
+    assert backward == forward[::-1]
+
+    # Test datetime numeric_range reverse iteration near limits
+    dt_values = numeric_range(
+        datetime.min,
+        datetime.min + timedelta(days=2),
+        timedelta(days=1),
+    )
+    assert list(reversed(dt_values)) == [
+        datetime.min + timedelta(days=1),
+        datetime.min,
+    ]

```
