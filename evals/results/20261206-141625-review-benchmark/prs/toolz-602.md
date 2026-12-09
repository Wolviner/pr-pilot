# Fix #602: `partition_all` outputs padding tokens on sequences with inaccurate `__len__`

status: verified

Fixes #602

### Summary

This PR updates `partition_all` in `toolz/itertoolz.py` to validate whether the expected length-based slice contains a padding token, falling back to the standard search if an inaccurate `__len__` is detected. A regression test has also been added in `tests/test_issue_repro.py` to ensure correct batching behavior for sequences with inaccurate lengths.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 203 | 2 | 0 | 0 |
| after | 204 | 2 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_partition_all_inaccurate_len`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..30424a2
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,19 @@
+import toolz
+
+class FakeSeqWithLen:
+    def __init__(self, items, fake_len):
+        self.items = items
+        self.fake_len = fake_len
+
+    def __iter__(self):
+        return iter(self.items)
+
+    def __len__(self):
+        return self.fake_len
+
+def test_partition_all_inaccurate_len():
+    # 5 items, but __len__ returns 7
+    seq = FakeSeqWithLen([0, 1, 2, 3, 4], 7)
+    res = list(toolz.partition_all(10, seq))
+    # Should not contain padding tokens like no_pad
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..93a99ca 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,7 +732,11 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            k = len(seq) % n
+            if k > 0 and prev[k - 1] is not no_pad:
+                yield prev[:k]
+            else:
+                raise TypeError
         except TypeError:
             # Get first index of no_pad without using .index()
             # https://github.com/pytoolz/toolz/issues/387

```
