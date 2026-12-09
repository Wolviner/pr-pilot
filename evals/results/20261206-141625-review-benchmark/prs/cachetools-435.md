# Fix #435: cachedmethod class access loses the explicitly supplied instance

status: verified

Fixes #435

### Summary

This PR fixes class-level access of cachedmethod-decorated methods when an instance is explicitly supplied as the first argument, by introducing a bound descriptor wrapper in _DescriptorBase.__get__ when obj is None. A new test file test_issue_repro.py verifies that calling Example.value(example, 3) works correctly and returns the cached result.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 338 | 0 | 0 | 0 |
| after | 339 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_cachedmethod_class_access_explicit_instance`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/src/cachetools/_cachedmethod.py b/src/cachetools/_cachedmethod.py
index 2a626ab..e82d447 100644
--- a/src/cachetools/_cachedmethod.py
+++ b/src/cachetools/_cachedmethod.py
@@ -82,13 +82,21 @@ class _DescriptorBase:
             )

     def __get__(self, obj, objtype=None):
-        wrapper = self.Wrapper(obj)  # type: ignore
         if obj is None:
-            # Return the wrapper itself without modification when accessed
-            # through the class to support class-level introspection, such
-            # as for mocking with autospec=True in unittest.mock.
-            pass
-        elif self.__attrname is not None:
+            # Return a callable descriptor that binds an explicitly supplied
+            # instance on invocation, while preserving autospec and introspection.
+            class _BoundDescriptor:
+                def __init__(self, descriptor):
+                    functools.update_wrapper(self, descriptor)
+                    self.__descriptor = descriptor
+                def __call__(self, instance, *args, **kwargs):
+                    return self.__descriptor.__get__(instance, type(instance))(*args, **kwargs)
+                def __getattr__(self, name):
+                    return getattr(self.__descriptor, name)
+            return _BoundDescriptor(self)
+
+        wrapper = self.Wrapper(obj)  # type: ignore
+        if self.__attrname is not None:
             # replace descriptor instance with wrapper in instance dict
             try:
                 # In case of a race condition where another thread already replaced
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..aabf0fe
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,14 @@
+from cachetools import Cache, cachedmethod
+
+def test_cachedmethod_class_access_explicit_instance():
+    class Example:
+        def __init__(self):
+            self.cache = Cache(2)
+
+        @cachedmethod(lambda self: self.cache)
+        def value(self, number):
+            return number * 2
+
+    example = Example()
+    assert example.value(3) == 6
+    assert Example.value(example, 3) == 6

```
