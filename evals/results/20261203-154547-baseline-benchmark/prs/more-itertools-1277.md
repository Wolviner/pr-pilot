# Fix #1277: zip_broadcast opens input iterables twice

status: verified

Fixes #1277

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 672 | 0 | 0 | 0 |
| after | 672 | 0 | 0 | 0 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index d435c2e..294a802 100755
--- a/more_itertools/more.py
+++ b/more_itertools/more.py
@@ -4671,15 +4671,15 @@ def zip_broadcast(*objects, scalar_types=(str, bytes), strict=False):
     different lengths.
     """

-    def is_scalar(obj):
+    def check_scalar(obj):
         if scalar_types and isinstance(obj, scalar_types):
-            return True
+            return True, None
         try:
-            iter(obj)
+            it = iter(obj)
         except TypeError:
-            return True
+            return True, None
         else:
-            return False
+            return False, it

     size = len(objects)
     if not size:
@@ -4688,10 +4688,11 @@ def zip_broadcast(*objects, scalar_types=(str, bytes), strict=False):
     new_item = [None] * size
     iterables, iterable_positions = [], []
     for i, obj in enumerate(objects):
-        if is_scalar(obj):
+        scalar, it = check_scalar(obj)
+        if scalar:
             new_item[i] = obj
         else:
-            iterables.append(iter(obj))
+            iterables.append(it)
             iterable_positions.append(i)

     if not iterables:

```
