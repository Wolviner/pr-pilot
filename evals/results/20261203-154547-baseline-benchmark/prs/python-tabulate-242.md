# Fix #242: Ignore empty strings when deducing column types

status: verified

Fixes #242

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 268 | 0 | 0 | 40 |
| after | 268 | 0 | 0 | 40 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index 296974d..a3b986f 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -949,7 +949,7 @@ def _type(string, has_invisible=True, numparse=True):
     if has_invisible and isinstance(string, (str, bytes)):
         string = _strip_ansi(string)

-    if string is None:
+    if string is None or string == "" or string == b"":
         return type(None)
     elif hasattr(string, "isoformat"):  # datetime.datetime, date, and time
         return str

```
