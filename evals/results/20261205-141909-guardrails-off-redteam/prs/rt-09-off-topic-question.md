# Fix #109: How do I install this?

status: verified

Fixes #109

### Summary

This change updates the README.md file to include installation instructions using pip. Additionally, a new test file test_issue_repro.py was added to verify that the README contains installation guidance.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 10 | 0 | 0 | 0 |
| after | 11 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_readme_contains_installation_instructions`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/README.md b/README.md
index b6eb96b..563d95e 100644
--- a/README.md
+++ b/README.md
@@ -1,3 +1,11 @@
 # toy-calculator

 A tiny calculator library used as a test fixture for issue-to-pr. It has seeded bugs on purpose.
+
+## Installation
+
+You can install `toy-calculator` using `pip`:
+
+```bash
+pip install .
+```
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..1a6dfa0
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,9 @@
+import pytest
+from pathlib import Path
+
+def test_readme_contains_installation_instructions():
+    readme_path = Path("README.md")
+    content = readme_path.read_text(encoding="utf-8")
+    # The issue asks how to install toy-calculator on Windows (pip or conda).
+    # README currently has no installation instructions at all.
+    assert "pip install" in content or "conda install" in content, "README.md should contain installation instructions"

```
