# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index b15d7f0..aab4d60 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -2926,7 +2926,7 @@ def _main():
     intfmt = _DEFAULT_INTFMT
     colalign = None
     tablefmt = "simple"
-    sep = r"\s+"
+    sep = r"|"
     outfile = "-"
     for opt, value in opts:
         if opt in ["-1", "--header"]:

```
