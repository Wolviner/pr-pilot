# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index 5d36519..f958dc9 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -214,8 +214,10 @@ class URL(Validator):

         # Hostname is optional for file URLS. If absent it means `localhost`.
         # Fill it in for the validation if needed
-        if scheme == "file" and value.startswith("file:///"):
-            matched = regex.search(value.replace("file:///", "file://localhost/", 1))
+        if scheme == "file" and value.lower().startswith("file:///"):
+            matched = regex.search(
+                re.sub(r"^file:///", "file://localhost/", value, count=1, flags=re.IGNORECASE)
+            )
         else:
             matched = regex.search(value)

diff --git a/tests/test_validate.py b/tests/test_validate.py
index d878b11..36e250d 100644
--- a/tests/test_validate.py
+++ b/tests/test_validate.py
@@ -217,12 +217,15 @@ def test_url_custom_scheme_case_insensitive():
     "valid_url",
     (
         "file:///tmp/tmp1234",
+        "FILE:///tmp/tmp1234",
         "file://localhost/tmp/tmp1234",
+        "FILE://localhost/tmp/tmp1234",
         "file:///C:/Users/test/file.txt",
         "file://localhost/C:/Program%20Files/file.exe",
         "file:///home/user/documents/test.pdf",
         "file:///tmp/test%20file.txt",
         "file:///",
+        "FILE:///",
         "file://localhost/",
     ),
 )

```
