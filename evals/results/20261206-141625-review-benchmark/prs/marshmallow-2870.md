# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index ee89f76..333facd 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -187,7 +187,10 @@ class URL(Validator):
         self.relative = relative
         self.absolute = absolute
         self.error: str = error or self.default_message
-        self.schemes = schemes or self.default_schemes
+        if schemes is None:
+            self.schemes = self.default_schemes
+        else:
+            self.schemes = {scheme.lower() for scheme in schemes}
         self.require_tld = require_tld

     def _repr_args(self) -> str:
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..1a5aea4
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,8 @@
+from marshmallow.validate import URL
+from marshmallow import ValidationError
+import pytest
+
+def test_url_validator_case_insensitive_schemes():
+    validator = URL(schemes=["A"])
+    # Should not raise ValidationError since scheme "A" matches "a" case-insensitively
+    assert validator("A://example.com") == "A://example.com"

```
