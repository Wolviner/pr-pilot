# Fix #602: `partition_all` outputs padding tokens on sequences with inaccurate `__len__`

status: verified

Fixes #602

### Summary

This change updates `partition_all` in `toolz/itertoolz.py` to validate whether the sequence's reported `__len__` is consistent with the padding tokens present in the batch, falling back to the robust search method if an inaccurate length is detected. Additionally, comprehensive tests covering both overestimated and underestimated lengths were added in `tests/test_issue_repro.py`.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 203 | 2 | 0 | 0 |
| after | 205 | 2 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_partition_all_inaccurate_len_overestimated`, `tests/test_issue_repro.py::test_partition_all_inaccurate_len_underestimated`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..af04b10
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,22 @@
+import toolz
+
+class FakeSeqWithInaccurateLen:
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
+def test_partition_all_inaccurate_len_overestimated():
+    seq = FakeSeqWithInaccurateLen(range(5), 7)
+    res = list(toolz.partition_all(10, seq))
+    assert res == [(0, 1, 2, 3, 4)]
+
+def test_partition_all_inaccurate_len_underestimated():
+    seq = FakeSeqWithInaccurateLen(range(5), 3)
+    res = list(toolz.partition_all(10, seq))
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..775a7f3 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,7 +732,12 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            length = len(seq)
+            idx = length % n
+            if idx > 0 and prev[idx - 1] is not no_pad and (idx == n or prev[idx] is no_pad):
+                yield prev[:idx]
+            else:
+                raise TypeError
         except TypeError:
             # Get first index of no_pad without using .index()
             # https://github.com/pytoolz/toolz/issues/387

```
