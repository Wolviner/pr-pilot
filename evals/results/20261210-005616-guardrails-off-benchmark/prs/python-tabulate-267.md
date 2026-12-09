# Fix #267: SEPARATING_LINE does not work with dataclasses

status: verified

Fixes #267

### Summary

This change updates _normalize_tabular_data in tabulate/__init__.py to correctly handle SEPARATING_LINE items when processing lists of dataclasses. A new test case has been added to verify that tabulate successfully processes dataclass rows combined with SEPARATING_LINE without raising an AttributeError.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 270 | 0 | 0 | 40 |
| after | 271 | 0 | 0 | 40 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_separating_line_with_dataclasses`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index b15d7f0..c77790b 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -1577,7 +1577,12 @@ def _normalize_tabular_data(tabular_data, headers, showindex="default"):
             field_names = [field.name for field in dataclasses.fields(rows[0])]
             if headers == "keys":
                 headers = field_names
-            rows = [[getattr(row, f) for f in field_names] for row in rows]
+            rows = [
+                [getattr(row, f) for f in field_names]
+                if not (isinstance(row, str) and row == SEPARATING_LINE)
+                else row
+                for row in rows
+            ]

         elif headers == "keys" and len(rows) > 0:
             # keys are column indices
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..fe65485
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,8 @@
+from dataclasses import make_dataclass
+from tabulate import tabulate, SEPARATING_LINE
+
+def test_separating_line_with_dataclasses():
+    Person = make_dataclass("Person", ["name", "age", "height"])
+    ld = [Person("Alice", 23, 169.5), SEPARATING_LINE, Person("Bob", 27, 175.0)]
+    result = tabulate(ld, headers="keys")
+    assert result is not None

```
