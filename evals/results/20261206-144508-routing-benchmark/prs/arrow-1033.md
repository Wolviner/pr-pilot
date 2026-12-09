# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..074f0cb
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,7 @@
+from decimal import Decimal
+import arrow
+
+def test_get_from_decimal():
+    d = Decimal("1600000000")
+    arw = arrow.get(d)
+    assert arw.timestamp() == 1600000000

```
