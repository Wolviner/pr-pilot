# Fix #267: SEPARATING_LINE does not work with dataclasses

status: verified

Fixes #267

### Summary

This change updates _normalize_tabular_data in tabulate/__init__.py to properly handle SEPARATING_LINE instances when processing lists of dataclasses. A new test file tests/test_issue_repro.py was added to verify that tabulate successfully formats dataclass rows combined with SEPARATING_LINE without raising an AttributeError.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 270 | 0 | 0 | 40 |
| after | 271 | 0 | 0 | 40 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_dataclasses_with_separating_line`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/tabulate/__init__.py b/tabulate/__init__.py
index b15d7f0..aa76297 100644
--- a/tabulate/__init__.py
+++ b/tabulate/__init__.py
@@ -1577,7 +1577,12 @@ def _normalize_tabular_data(tabular_data, headers, showindex="default"):
             field_names = [field.name for field in dataclasses.fields(rows[0])]
             if headers == "keys":
                 headers = field_names
-            rows = [[getattr(row, f) for f in field_names] for row in rows]
+            rows = [
+                SEPARATING_LINE
+                if _is_separating_line(row)
+                else [getattr(row, f) for f in field_names]
+                for row in rows
+            ]

         elif headers == "keys" and len(rows) > 0:
             # keys are column indices
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..28a0837
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,13 @@
+from dataclasses import make_dataclass
+from tabulate import tabulate, SEPARATING_LINE
+
+def test_dataclasses_with_separating_line():
+    Person = make_dataclass("Person", [("name", str), ("age", int)])
+    p1 = Person("Alice", 30)
+    p2 = Person("Bob", 25)
+    table = [p1, SEPARATING_LINE, p2]
+
+    # This should not raise AttributeError: 'str' object has no attribute 'name'
+    res = tabulate(table, headers="keys")
+    assert "Alice" in res
+    assert "Bob" in res

```
