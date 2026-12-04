# Fix #1152: Minor bug in numeric_range()

status: verified

Fixes #1152

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 651 | 0 | 0 | 0 |
| after | 651 | 0 | 0 | 0 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index 3703a9c..b3f0947 100755
--- a/more_itertools/more.py
+++ b/more_itertools/more.py
@@ -2402,6 +2402,8 @@ class numeric_range(Sequence):
         )

     def __reversed__(self):
+        if not self:
+            return iter(())
         return iter(
             numeric_range(
                 self._get_by_index(-1), self._start - self._step, -self._step

```
