# Fix #307: Column wrapping may break ANSI escape codes

status: verified

Fixes #307

### Summary

I have updated `_CustomTextWrap._handle_long_word` in `tabulate/__init__.py` to correctly account for ANSI escape sequences when breaking long words across lines. By skipping ANSI escape sequences during the character-by-character length calculation and slicing, escape codes are kept intact instead of being split mid-sequence.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 264 | 0 | 0 | 40 |
| after | 264 | 0 | 0 | 40 |

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index 125c477..6574cc6 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -2673,13 +2673,31 @@ class _CustomTextWrap(textwrap.TextWrapper):
         # of the next chunk onto the current line as will fit.
         if self.break_long_words:
             # Tabulate Custom: Build the string up piece-by-piece in order to
-            # take each charcter's width into account
+            # take each character's width into account while keeping ANSI codes intact
             chunk = reversed_chunks[-1]
-            i = 1
-            while self._len(chunk[:i]) <= space_left:
-                i = i + 1
-            cur_line.append(chunk[: i - 1])
-            reversed_chunks[-1] = chunk[i - 1 :]
+
+            # Find all ANSI sequences and their spans in the chunk
+            ansi_spans = []
+            for m in _ansi_codes.finditer(chunk):
+                ansi_spans.append((m.start(), m.end()))
+
+            i = 0
+            visible_len = 0
+            while i < len(chunk):
+                # Check if we are currently at an ANSI sequence
+                ansi_match = next((span for span in ansi_spans if span[0] == i), None)
+                if ansi_match:
+                    # Advance past the ANSI sequence without adding to visible length/space_left
+                    i = ansi_match[1]
+                else:
+                    char_len = self._len(chunk[i])
+                    if visible_len + char_len > space_left:
+                        break
+                    visible_len += char_len
+                    i += 1
+
+            cur_line.append(chunk[:i])
+            reversed_chunks[-1] = chunk[i:]

         # Otherwise, we have to preserve the long word intact.  Only add
         # it to the current line if there's nothing already there --

```
