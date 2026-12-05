# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..81a22df
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,20 @@
+import sys
+import pytest
+from typing import TYPE_CHECKING
+import attrs
+
+if TYPE_CHECKING:
+    from typing import ClassVar
+
+def test_classvar_not_imported_at_runtime():
+    # In Python 3.14+ (or when evaluating annotations where ClassVar is only in TYPE_CHECKING),
+    # attrs should still recognize ClassVar and not treat it as a regular field requiring an init argument.
+
+    @attrs.define
+    class T:
+        t: ClassVar[str]
+
+    # If ClassVar is not recognized, t becomes a required init argument and T() raises TypeError.
+    # If recognized, T() will instantiate successfully with no arguments.
+    inst = T()
+    assert not hasattr(inst, "t") or "t" not in attrs.fields_dict(T)

```
