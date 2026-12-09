# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index 3d2ce44..6a7b1e9 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -293,8 +293,8 @@ class Email(Validator):
         if domain_part not in self.DOMAIN_WHITELIST:
             if not self.DOMAIN_REGEX.match(domain_part):
                 try:
-                    domain_part = domain_part.encode("idna").decode("ascii")
-                except UnicodeError:
+                    domain_part = domain_part.lower().encode("idna").decode("ascii")
+                except (UnicodeError, LookupError):
                     pass
                 else:
                     if self.DOMAIN_REGEX.match(domain_part):

```
