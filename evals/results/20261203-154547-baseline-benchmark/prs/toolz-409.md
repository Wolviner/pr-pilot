# Fix #409: Py37: accumulate raises StopIteration when input list is empty

status: verified

Fixes #409

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 193 | 6 | 0 | 0 |
| after | 193 | 6 | 0 | 0 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 71c7ddc..429f6c3 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -56,7 +56,13 @@ def accumulate(binop, seq, initial=no_default):
         itertools.accumulate :  In standard itertools for Python 3.2+
     """
     seq = iter(seq)
-    result = next(seq) if initial == no_default else initial
+    if initial == no_default:
+        try:
+            result = next(seq)
+        except StopIteration:
+            return
+    else:
+        result = initial
     yield result
     for elem in seq:
         result = binop(result, elem)

```
