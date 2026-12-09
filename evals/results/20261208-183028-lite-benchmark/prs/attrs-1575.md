# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..9171dd2
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,17 @@
+from typing import TYPE_CHECKING
+import attrs
+import pytest
+
+if TYPE_CHECKING:
+    from typing import ClassVar
+
+def test_classvar_not_imported_type_checking():
+    @attrs.define
+    class T:
+        t: ClassVar[str]
+
+    # In Python 3.14 / PEP 649 (or when annotations are evaluated at runtime and ClassVar is only in TYPE_CHECKING),
+    # attrs might treat ClassVar as a normal field if it fails to recognize it, raising TypeError when calling T() without args.
+    # If recognized as ClassVar, it should not be an instance attribute, so T() needs no arguments.
+    t_inst = T()
+    assert "t" not in attrs.fields_dict(T)

```
