# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/attr/_make.py b/src/attr/_make.py
index 04104d9..e58acdf 100644
--- a/src/attr/_make.py
+++ b/src/attr/_make.py
@@ -297,6 +297,11 @@ def _is_class_var(annot):
     annotations which would put attrs-based classes at a performance
     disadvantage compared to plain old classes.
     """
+    if isinstance(annot, typing.ForwardRef):
+        annot = annot.__forward_arg__
+    elif type(annot).__name__ == "ForwardRef" and hasattr(annot, "__forward_arg__"):
+        annot = annot.__forward_arg__
+
     annot = str(annot)

     # Annotation can be quoted.
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..21d9641
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,16 @@
+from __future__ import annotations
+
+from typing import TYPE_CHECKING
+import attrs
+
+if TYPE_CHECKING:
+    from typing import ClassVar
+
+def test_classvar_type_checking_ignored():
+    @attrs.define
+    class T:
+        t: ClassVar[str]
+
+    inst = T()
+    assert "T()" == repr(inst)
+    assert "t" not in attrs.fields_dict(T)

```
