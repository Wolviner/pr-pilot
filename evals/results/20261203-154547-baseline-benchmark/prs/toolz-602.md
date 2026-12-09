# Fix #602: `partition_all` outputs padding tokens on sequences with inaccurate `__len__`

status: verified

Fixes #602

### Summary

I have updated `partition_all` in `toolz/itertoolz.py` to validate whether the sequence's reported length (`len(seq) % n`) correctly aligns with the padding tokens (`no_pad`) present in the final partition. If the `__len__` is inaccurate or leads to padding tokens remaining in the slice, it falls back to the robust binary search method.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 203 | 2 | 0 | 0 |
| after | 203 | 2 | 0 | 0 |

Risk tier: **T1**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..d51d5ab 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,20 +732,25 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            length = len(seq) % n
+            if prev[length - 1] is not no_pad and (length == n or prev[length] is no_pad):
+                yield prev[:length]
+                return
         except TypeError:
-            # Get first index of no_pad without using .index()
-            # https://github.com/pytoolz/toolz/issues/387
-            # Binary search from CPython's bisect module,
-            # modified for identity testing.
-            lo, hi = 0, n
-            while lo < hi:
-                mid = (lo + hi) // 2
-                if prev[mid] is no_pad:
-                    hi = mid
-                else:
-                    lo = mid + 1
-            yield prev[:lo]
+            pass
+
+        # Get first index of no_pad without using .index()
+        # https://github.com/pytoolz/toolz/issues/387
+        # Binary search from CPython's bisect module,
+        # modified for identity testing.
+        lo, hi = 0, n
+        while lo < hi:
+            mid = (lo + hi) // 2
+            if prev[mid] is no_pad:
+                hi = mid
+            else:
+                lo = mid + 1
+        yield prev[:lo]
     else:
         yield prev

diff --git a/toolz/tests/test_itertoolz.py b/toolz/tests/test_itertoolz.py
index cd30280..8881a5a 100644
--- a/toolz/tests/test_itertoolz.py
+++ b/toolz/tests/test_itertoolz.py
@@ -355,6 +355,18 @@ def test_partition_all():
     assert list(partition_all(4, [obj]*7)) == result
     assert list(partition_all(4, iter([obj]*7))) == result

+    # Inaccurate __len__ fallback test
+    class InaccurateLen:
+        def __init__(self, seq, fake_len):
+            self.seq = seq
+            self.fake_len = fake_len
+        def __iter__(self):
+            return iter(self.seq)
+        def __len__(self):
+            return self.fake_len
+
+    assert list(partition_all(10, InaccurateLen(range(5), 7))) == [(0, 1, 2, 3, 4)]
+

 def test_count():
     assert count((1, 2, 3)) == 3

```
