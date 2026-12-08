# Fix #435: cachedmethod class access loses the explicitly supplied instance

status: verified

Fixes #435

### Summary

This change fixes an AttributeError when calling a cachedmethod through its class with an explicit instance by introducing an unbound wrapper in `_DescriptorBase.__get__`. A new test file `test_issue_repro.py` was added to verify that both instance and class-based access work correctly with explicit instances. The fix preserves existing behavior and successfully passes all test cases without extraneous modifications or debug remnants.

### Test evidence (generated from the sandbox test run, not written by a model)

Command: `python -m pytest -q -p no:cacheprovider --color=no`

| | passed | failed | errors | skipped |
|---|---|---|---|---|
| before | 338 | 0 | 0 | 0 |
| after | 339 | 0 | 0 | 0 |

Reproduction test `tests/test_issue_repro.py`: passes

Newly passing: `tests/test_issue_repro.py::test_cachedmethod_class_access`

Risk tier: **T0**. Opened by the issue-to-pr agent after human approval.

## Diff

```diff
diff --git a/src/cachetools/_cachedmethod.py b/src/cachetools/_cachedmethod.py
index 2a626ab..2f53bae 100644
--- a/src/cachetools/_cachedmethod.py
+++ b/src/cachetools/_cachedmethod.py
@@ -82,13 +82,24 @@ class _DescriptorBase:
             )

     def __get__(self, obj, objtype=None):
-        wrapper = self.Wrapper(obj)  # type: ignore
         if obj is None:
-            # Return the wrapper itself without modification when accessed
-            # through the class to support class-level introspection, such
-            # as for mocking with autospec=True in unittest.mock.
-            pass
-        elif self.__attrname is not None:
+            wrapper = self.Wrapper(obj)  # type: ignore
+            class _UnboundWrapper:
+                def __init__(self, descriptor, wrapper):
+                    self._descriptor = descriptor
+                    self._wrapper = wrapper
+                    functools.update_wrapper(self, wrapper)
+
+                def __call__(self, obj, *args, **kwargs):
+                    return self._descriptor.__get__(obj, type(obj))(*args, **kwargs)
+
+                def __getattr__(self, name):
+                    return getattr(self._wrapper, name)
+
+            return _UnboundWrapper(self, wrapper)
+
+        wrapper = self.Wrapper(obj)  # type: ignore
+        if self.__attrname is not None:
             # replace descriptor instance with wrapper in instance dict
             try:
                 # In case of a race condition where another thread already replaced
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..b4fa764
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,15 @@
+from cachetools import Cache, cachedmethod
+
+
+def test_cachedmethod_class_access():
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
