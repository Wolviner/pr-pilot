# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index ee89f76..e7850fd 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -187,7 +187,9 @@ class URL(Validator):
         self.relative = relative
         self.absolute = absolute
         self.error: str = error or self.default_message
-        self.schemes = schemes or self.default_schemes
+        self.schemes = (
+            {s.lower() for s in schemes} if schemes else self.default_schemes
+        )
         self.require_tld = require_tld

     def _repr_args(self) -> str:
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..7421877
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,11 @@
+import pytest
+from marshmallow import ValidationError
+from marshmallow.validate import URL
+
+
+def test_url_custom_scheme_case_insensitive():
+    validator = URL(schemes=["A"])
+    assert validator("A://example.com") == "A://example.com"
+
+    validator_lower = URL(schemes=["a"])
+    assert validator_lower("A://example.com") == "A://example.com"
diff --git a/tests/test_validate.py b/tests/test_validate.py
index 783e900..664fd3d 100644
--- a/tests/test_validate.py
+++ b/tests/test_validate.py
@@ -204,6 +204,10 @@ def test_url_custom_scheme():
     validator = validate.URL(schemes={"http", "https", "ws"})
     assert validator(url) == url

+    validator_upper = validate.URL(schemes={"HTTP", "HTTPS", "WS"})
+    assert validator_upper(url) == url
+    assert validator_upper("WS://test.test") == "WS://test.test"
+

 @pytest.mark.parametrize(
     "valid_url",

```
