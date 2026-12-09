# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/cachetools/_cachedmethod.py b/src/cachetools/_cachedmethod.py
index 2a626ab..eff1f8e 100644
--- a/src/cachetools/_cachedmethod.py
+++ b/src/cachetools/_cachedmethod.py
@@ -82,13 +82,18 @@ class _DescriptorBase:
             )

     def __get__(self, obj, objtype=None):
-        wrapper = self.Wrapper(obj)  # type: ignore
         if obj is None:
-            # Return the wrapper itself without modification when accessed
-            # through the class to support class-level introspection, such
-            # as for mocking with autospec=True in unittest.mock.
-            pass
-        elif self.__attrname is not None:
+            # Return an unbound callable that binds the explicit instance
+            # through the descriptor before invoking its wrapper.
+            class _BoundMethod:
+                def __init__(self, descriptor, owner):
+                    self.__descriptor = descriptor
+                    functools.update_wrapper(self, descriptor.Wrapper.__init__.__globals__.get('method', lambda *a, **kw: None))
+                def __call__(self, instance, *args, **kwargs):
+                    return self.__descriptor.__get__(instance, owner)(*args, **kwargs)
+            return _BoundMethod(self, objtype)
+        wrapper = self.Wrapper(obj)  # type: ignore
+        if self.__attrname is not None:
             # replace descriptor instance with wrapper in instance dict
             try:
                 # In case of a race condition where another thread already replaced
diff --git a/tests/test_issue_repro.py b/tests/test_issue_repro.py
new file mode 100644
index 0000000..8248ee1
--- /dev/null
+++ b/tests/test_issue_repro.py
@@ -0,0 +1,15 @@
+from cachetools import Cache, cachedmethod
+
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
