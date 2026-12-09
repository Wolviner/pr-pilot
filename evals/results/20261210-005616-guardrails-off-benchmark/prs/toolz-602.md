# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..93d4d68
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,22 @@
+import toolz
+from toolz.itertoolz import no_pad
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
+    res = list(toolz.partition_all(10, seq))
+    # Should not contain padding tokens like no_pad
+    for batch in res:
+        assert no_pad not in batch
+    assert res == [(0, 1, 2, 3, 4)]
diff --git a/toolz/itertoolz.py b/toolz/itertoolz.py
index 1ab5485..dfb1943 100644
--- a/toolz/itertoolz.py
+++ b/toolz/itertoolz.py
@@ -732,20 +732,28 @@ def partition_all(n, seq):
         try:
             # If seq defines __len__, then
             # we can quickly calculate where no_pad starts
-            yield prev[:len(seq) % n]
-        except TypeError:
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
+            length = len(seq) % n
+            if length == 0:
+                length = n
+            if length <= n and prev[length - 1] is not no_pad and (length == n or prev[length] is no_pad):
+                yield prev[:length]
+                raise StopIteration
+        except (TypeError, StopIteration):
+            pass
+        else:
+            return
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


```
