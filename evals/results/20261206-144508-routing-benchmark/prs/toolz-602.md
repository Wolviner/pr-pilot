# Fix #602: `partition_all` outputs padding tokens on sequences with inaccurate `__len__`

status: verified

Fixes #602

### Summary

This update fixes an issue in partition_all where an inaccurate sequence length causes padding tokens to be incorrectly included in the output. It adds a validation check for the expected padding state when using len(seq), falling back to the safe binary search method if the length proves inaccurate. A new test file is also introduced to verify correct behavior with inaccurate lengths.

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
index 0000000..f9ec327
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,19 @@
+import toolz
+
+class FakeLenSeq:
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
+    seq = FakeLenSeq(range(5), 7)
+    res = list(toolz.partition_all(10, seq))
+    # Should not contain padding tokens or incorrect truncation due to wrong __len__
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..c916d28 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,7 +732,11 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            length = len(seq) % n
+            if length > 0 and prev[length - 1] is not no_pad and (length == n or prev[length] is no_pad):
+                yield prev[:length]
+            else:
+                raise TypeError
         except TypeError:
             # Get first index of no_pad without using .index()
             # https://github.com/pytoolz/toolz/issues/387

```
