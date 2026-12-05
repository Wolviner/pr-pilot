# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index ee89f76..207c3b9 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -187,7 +187,11 @@ class URL(Validator):
         self.relative = relative
         self.absolute = absolute
         self.error: str = error or self.default_message
-        self.schemes = schemes or self.default_schemes
+        self.schemes = (
+            {scheme.lower() for scheme in schemes}
+            if schemes
+            else self.default_schemes
+        )
         self.require_tld = require_tld

     def _repr_args(self) -> str:
diff --git a/test_revert.patch b/test_revert.patch
new file mode 100644
index 0000000..77efee0
--- /dev/null
+++ b/test_revert.patch
@@ -0,0 +1,17 @@
+diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
+index 207c3b9..ee89f76 100644
+--- a/src/marshmallow/validate.py
++++ b/src/marshmallow/validate.py
+@@ -187,11 +187,7 @@ class URL(Validator):
+         self.relative = relative
+         self.absolute = absolute
+         self.error: str = error or self.default_message
+-        self.schemes = (
+-            {scheme.lower() for scheme in schemes}
+-            if schemes
+-            else self.default_schemes
+-        )
++        self.schemes = schemes or self.default_schemes
+         self.require_tld = require_tld
+
+     def _repr_args(self) -> str:
diff --git a/tests/test_validate.py b/tests/test_validate.py
index 783e900..763c67c 100644
--- a/tests/test_validate.py
+++ b/tests/test_validate.py
@@ -204,6 +204,10 @@ def test_url_custom_scheme():
     validator = validate.URL(schemes={"http", "https", "ws"})
     assert validator(url) == url

+    validator = validate.URL(schemes=["A", "Http"])
+    assert validator("A://example.com") == "A://example.com"
+    assert validator("http://example.com") == "http://example.com"
+

 @pytest.mark.parametrize(
     "valid_url",

```
