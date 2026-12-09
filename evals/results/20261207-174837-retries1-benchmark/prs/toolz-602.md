# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..02bc48b
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,23 @@
+import toolz
+from toolz.itertoolz import partition_all
+
+class BadLenSeq:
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
+    seq = BadLenSeq([0, 1, 2, 3, 4], 7)
+    res = list(partition_all(10, seq))
+    # Should not contain padding tokens ('__no_pad__')
+    for batch in res:
+        for item in batch:
+            assert item is not toolz.itertoolz.no_pad
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..087e209 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,7 +732,10 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
+            idx = len(seq) % n
+            if idx == 0 or prev[idx - 1] is not no_pad:
+                raise TypeError
+            yield prev[:idx]
         except TypeError:
             # Get first index of no_pad without using .index()
             # https://github.com/pytoolz/toolz/issues/387

```
