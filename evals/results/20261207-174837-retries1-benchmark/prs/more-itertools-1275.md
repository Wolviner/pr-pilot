# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index 83131cb..0984aed 100755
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
+        return (self[i] for i in range(len(self) - 1, -1, -1))

     def count(self, value):
         return int(value in self)
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..de17102
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,16 @@
+from datetime import datetime, timedelta
+from more_itertools import numeric_range
+
+
+def test_numeric_range_reversed_float():
+    values = numeric_range(0.0, 1.0, 0.1)
+    assert list(reversed(values)) == list(values)[::-1]
+
+
+def test_numeric_range_reversed_datetime_limits():
+    values = numeric_range(
+        datetime.min,
+        datetime.min + timedelta(days=2),
+        timedelta(days=1),
+    )
+    assert list(reversed(values)) == list(values)[::-1]

```
