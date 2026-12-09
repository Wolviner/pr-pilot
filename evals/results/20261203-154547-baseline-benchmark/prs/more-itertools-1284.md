# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/more_itertools/more.py b/more_itertools/more.py
index e90b893..83b7510 100755
--- a/more_itertools/more.py
+++ b/more_itertools/more.py
@@ -1181,7 +1181,7 @@ class bucket:
     def __init__(self, iterable, key, validator=None):
         self._it = iter(iterable)
         self._key = key
-        self._cache = defaultdict(deque)
+        self._cache = {}
         self._validator = validator or (lambda x: True)

     def __contains__(self, value):
@@ -1193,7 +1193,7 @@ class bucket:
         except StopIteration:
             return False
         else:
-            self._cache[value].appendleft(item)
+            self._cache.setdefault(value, deque()).appendleft(item)

         return True

@@ -1206,8 +1206,11 @@ class bucket:
         while True:
             # If we've cached some items that match the target value, emit
             # the first one and evict it from the cache.
-            if self._cache[value]:
-                yield self._cache[value].popleft()
+            cache = self._cache.get(value)
+            if cache:
+                yield cache.popleft()
+                if not cache:
+                    del self._cache[value]
             # Otherwise we need to advance the parent iterator to search for
             # a matching item, caching the rest.
             else:
@@ -1221,13 +1224,13 @@ class bucket:
                         yield item
                         break
                     elif self._validator(item_value):
-                        self._cache[item_value].append(item)
+                        self._cache.setdefault(item_value, deque()).append(item)

     def __iter__(self):
         for item in self._it:
             item_value = self._key(item)
             if self._validator(item_value):
-                self._cache[item_value].append(item)
+                self._cache.setdefault(item_value, deque()).append(item)

         return iter(self._cache)

diff --git a/tests/test_bucket_phantom.py b/tests/test_bucket_phantom.py
new file mode 100644
index 0000000..aa5be8f
--- /dev/null
+++ b/tests/test_bucket_phantom.py
@@ -0,0 +1,16 @@
+from unittest import TestCase
+import more_itertools as mi
+
+class BucketPhantomTests(TestCase):
+    def test_phantom_keys(self):
+        iterable = ['a1', 'b1', 'a2']
+        s = mi.bucket(iterable, key=lambda x: x[0])
+        self.assertFalse('c' in s)
+        self.assertEqual(sorted(s), ['a', 'b'])
+        self.assertEqual(list(s['c']), [])
+        self.assertNotIn('c', s)
+
+        # Test lookup directly
+        s2 = mi.bucket(['a1', 'b1'], key=lambda x: x[0])
+        self.assertEqual(list(s2['zzz']), [])
+        self.assertEqual(sorted(s2), ['a', 'b'])

```
