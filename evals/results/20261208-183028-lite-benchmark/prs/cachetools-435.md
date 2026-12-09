# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/cachetools/_cachedmethod.py b/src/cachetools/_cachedmethod.py
index 2a626ab..f34cffa 100644
--- a/src/cachetools/_cachedmethod.py
+++ b/src/cachetools/_cachedmethod.py
@@ -82,13 +82,19 @@ class _DescriptorBase:
             )

     def __get__(self, obj, objtype=None):
-        wrapper = self.Wrapper(obj)  # type: ignore
         if obj is None:
-            # Return the wrapper itself without modification when accessed
-            # through the class to support class-level introspection, such
-            # as for mocking with autospec=True in unittest.mock.
-            pass
-        elif self.__attrname is not None:
+            descriptor = self
+            class _UnboundWrapper:
+                def __init__(self):
+                    try:
+                        functools.update_wrapper(self, descriptor.Wrapper(None))
+                    except Exception:
+                        pass
+                def __call__(self, instance, *args, **kwargs):
+                    return descriptor.__get__(instance, objtype)(*args, **kwargs)
+            return _UnboundWrapper()
+
+        wrapper = self.Wrapper(obj)  # type: ignore
             # replace descriptor instance with wrapper in instance dict
             try:
                 # In case of a race condition where another thread already replaced
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..6c81f1b
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,14 @@
+from cachetools import Cache, cachedmethod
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
