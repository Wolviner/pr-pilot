# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/attr/_make.py b/src/attr/_make.py
index 04104d9..8dfae3c 100644
--- a/src/attr/_make.py
+++ b/src/attr/_make.py
@@ -9,6 +9,7 @@ import itertools
 import linecache
 import sys
 import types
+import typing
 import unicodedata
 import weakref

@@ -297,6 +298,13 @@ def _is_class_var(annot):
     annotations which would put attrs-based classes at a performance
     disadvantage compared to plain old classes.
     """
+    if isinstance(annot, typing.ForwardRef):
+        # Python 3.14+ annotationlib / ForwardRef might hold ClassVar
+        annot_str = getattr(annot, "__forward_arg__", None) or getattr(annot, "forward_arg", None)
+        if annot_str:
+            if _is_class_var(annot_str):
+                return True
+
     annot = str(annot)

     # Annotation can be quoted.
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..63795c0
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,15 @@
+from typing import TYPE_CHECKING
+import attrs
+import pytest
+
+if TYPE_CHECKING:
+    from typing import ClassVar
+
+
+def test_classvar_under_type_checking():
+    @attrs.define
+    class T:
+        t: ClassVar[str]  # type: ignore[name-defined]
+
+    t_inst = T()
+    assert "t" not in [a.name for a in attrs.fields(T)]

```
