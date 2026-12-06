# Fix #602: `partition_all` outputs padding tokens on sequences with inaccurate `__len__`

status: verified

Fixes #602

### Summary

We updated `partition_all` in `toolz/itertoolz.py` to verify whether `len(seq) % n` correctly points to a non-padding boundary by checking `prev[length - 1]`. If the check fails due to an inaccurate or overestimated `__len__`, it falls back to the safe binary search method. Additionally, a test case covering sequences with inaccurate `__len__` was added to `toolz/tests/test_itertoolz.py`.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 203 | 2 | 0 | 0 |
| after | 204 | 2 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_partition_all_inaccurate_len`

Risk tier: **T1**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..f0a35e1
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,20 @@
+import toolz
+from toolz.itertoolz import no_pad
+
+class DummySeqWithInaccurateLen:
+    def __init__(self, items, inaccurate_len):
+        self.items = items
+        self.inaccurate_len = inaccurate_len
+
+    def __iter__(self):
+        return iter(self.items)
+
+    def __len__(self):
+        return self.inaccurate_len
+
+def test_partition_all_inaccurate_len():
+    # 5 items, but __len__ returns 7
+    seq = DummySeqWithInaccurateLen(range(5), 7)
+    res = list(toolz.partition_all(10, seq))
+    # Should be [(0, 1, 2, 3, 4)], not containing no_pad
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..abfa171 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,7 +732,10 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            length = len(seq) % n
+            if length == 0 or prev[length - 1] is no_pad:
+                raise TypeError
+            yield prev[:length]
         except TypeError:
             # Get first index of no_pad without using .index()
             # https://github.com/pytoolz/toolz/issues/387
diff --git a/toolz/tests/test_itertoolz.py b/toolz/tests/test_itertoolz.py
index cd30280..56d7edb 100644
--- a/toolz/tests/test_itertoolz.py
+++ b/toolz/tests/test_itertoolz.py
@@ -344,6 +344,18 @@ def test_partition_all():
     assert list(partition_all(3, range(5))) == [(0, 1, 2), (3, 4)]
     assert list(partition_all(2, [])) == []

+    # Regression test: inaccurate __len__
+    class InaccurateLen:
+        def __init__(self, items, length):
+            self.items = items
+            self.length = length
+        def __iter__(self):
+            return iter(self.items)
+        def __len__(self):
+            return self.length
+
+    assert list(partition_all(10, InaccurateLen(range(5), 7))) == [(0, 1, 2, 3, 4)]
+
     # Regression test: https://github.com/pytoolz/toolz/issues/387
     class NoCompare:
         def __eq__(self, other):

```
