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
| after | 680 | 0 | 0 | 0 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index 83131cb..62406e8 100755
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
+        return (self._get_by_index(i) for i in range(self._len - 1, -1, -1))

     def count(self, value):
         return int(value in self)

```
