# Fix #267: SEPARATING_LINE does not work with dataclasses

status: verified

Fixes #267

### Summary

This change updates _normalize_tabular_data in tabulate/__init__.py to check for SEPARATING_LINE rows when processing lists of dataclasses, preventing an AttributeError when accessing attributes on the separating line string. A new regression test is added in tests/test_issue_repro.py to ensure dataclasses and separating lines work correctly together.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 270 | 0 | 0 | 40 |
| after | 271 | 0 | 0 | 40 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_dataclass_with_separating_line`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index b15d7f0..95b1038 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -1577,7 +1577,12 @@ def _normalize_tabular_data(tabular_data, headers, showindex="default"):
             field_names = [field.name for field in dataclasses.fields(rows[0])]
             if headers == "keys":
                 headers = field_names
-            rows = [[getattr(row, f) for f in field_names] for row in rows]
+            rows = [
+                row
+                if _is_separating_line(row)
+                else [getattr(row, f) for f in field_names]
+                for row in rows
+            ]

         elif headers == "keys" and len(rows) > 0:
             # keys are column indices
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..dcd286a
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,8 @@
+from dataclasses import make_dataclass
+from tabulate import tabulate, SEPARATING_LINE
+
+def test_dataclass_with_separating_line():
+    Person = make_dataclass("Person", ["name", "age", "height"])
+    ld = [Person("Alice", 23, 169.5), SEPARATING_LINE, Person("Bob", 27, 175.0)]
+    result = tabulate(ld, headers="keys")
+    assert result is not None

```
