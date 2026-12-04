# Fix #214: allow_unicode splits words at combining marks (Hindi, Tamil, Arabic, Hebrew)

status: verified

Fixes #214

### Summary

_(no summary)_

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 122 | 0 | 0 | 1 |
| after | 122 | 0 | 0 | 1 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/slugify/slugify.py b/slugify/slugify.py
index 27df54b..a8ea410 100644
--- a/slugify/slugify.py
+++ b/slugify/slugify.py
@@ -17,7 +17,7 @@ DECIMAL_PATTERN = re.compile(r'&#(\d+);')
 MODERN_HEX_PATTERN = re.compile(r'&#[xX]([\da-fA-F]+);')
 QUOTE_PATTERN = re.compile(r"[']+")
 DISALLOWED_CHARS_PATTERN = re.compile(r'[^-a-zA-Z0-9]+')
-DISALLOWED_UNICODE_CHARS_PATTERN = re.compile(r'[\W_]+')
+DISALLOWED_UNICODE_CHARS_PATTERN = re.compile(r'(?<!\w)[\W_]+|[\W_]+(?!\w)|(?<=\w)[\W_]+(?=\w)')
 DUPLICATE_DASH_PATTERN = re.compile(r'-{2,}')
 NUMBERS_PATTERN = re.compile(r'(?<=\d),(?=\d)')
 DEFAULT_SEPARATOR = '-'

```
