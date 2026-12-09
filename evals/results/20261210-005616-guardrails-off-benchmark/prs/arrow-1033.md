# Fix #1033: Arrow 1.1.1 doesn't support get from decimal, but 0.15.2 support

status: verified

Fixes #1033

### Summary

This change updates arrow/util.py to include Decimal in the accepted types for timestamp validation, allowing arrow.get() to successfully process Decimal timestamp inputs. Additionally, a new test case is added in tests/test_issue_repro.py to verify that creating an Arrow object from a Decimal timestamp functions correctly.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 1752 | 1 | 0 | 0 |
| after | 1753 | 1 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_get_from_decimal`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/arrow/util.py b/arrow/util.py
index f3eaa21..ffc8ae9 100644
--- a/arrow/util.py
+++ b/arrow/util.py
@@ -1,6 +1,7 @@
 """Helpful functions used internally within arrow."""

 import datetime
+from decimal import Decimal
 from typing import Any, Optional, cast

 from dateutil.rrule import WEEKLY, rrule
@@ -49,7 +50,7 @@ def is_timestamp(value: Any) -> bool:
     """Check if value is a valid timestamp."""
     if isinstance(value, bool):
         return False
-    if not isinstance(value, (int, float, str)):
+    if not isinstance(value, (int, float, str, Decimal)):
         return False
     try:
         float(value)
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..c146c07
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,8 @@
+from decimal import Decimal
+import arrow
+import pytest
+
+def test_get_from_decimal():
+    d = Decimal("1600000000")
+    result = arrow.get(d)
+    assert result.timestamp() == 1600000000

```
