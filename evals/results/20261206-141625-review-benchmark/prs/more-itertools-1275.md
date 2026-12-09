# Fix #1275: numeric_range reverse iteration changes float values and overflows at datetime limits

status: verified

Fixes #1275

### Summary

This PR updates the __reversed__ method of numeric_range in more_itertools/more.py to iterate over indices in reverse order rather than reconstructing a new numeric_range. A new test file tests/test_issue_repro.py adds regression tests ensuring correct reverse iteration for both floating-point numbers and datetime objects.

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
index 0000000..56791af
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,20 @@
+from more_itertools import numeric_range
+from datetime import datetime, timedelta
+
+def test_numeric_range_reversed_float_and_datetime():
+    # Float test from issue description
+    values = numeric_range(0.0, 1.0, 0.1)
+    forward = list(values)
+    backward = list(reversed(values))
+    assert backward == forward[::-1]
+
+    # Datetime test from issue description
+    dt_values = numeric_range(
+        datetime.min,
+        datetime.min + timedelta(days=2),
+        timedelta(days=1),
+    )
+    assert list(reversed(dt_values)) == [
+        datetime(1, 1, 2, 0, 0),
+        datetime(1, 1, 1, 0, 0),
+    ]

```
