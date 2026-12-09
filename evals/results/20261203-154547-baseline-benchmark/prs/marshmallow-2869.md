# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/validate.py b/src/marshmallow/validate.py
index ca55114..a2f0866 100644
--- a/src/marshmallow/validate.py
+++ b/src/marshmallow/validate.py
@@ -626,7 +626,11 @@ class OneOf(Validator):
             of an attribute of the choice objects. Defaults to `str()`.
         """
         valuegetter = valuegetter if callable(valuegetter) else attrgetter(valuegetter)
-        pairs = zip_longest(self.choices, self.labels, fillvalue="")
+        choices = list(self.choices)
+        labels = list(self.labels)
+        if len(labels) > len(choices):
+            labels = labels[: len(choices)]
+        pairs = zip_longest(choices, labels, fillvalue="")

         return ((valuegetter(choice), label) for choice, label in pairs)

diff --git a/tests/test_validate.py b/tests/test_validate.py
index e5cb33a..4caad7f 100644
--- a/tests/test_validate.py
+++ b/tests/test_validate.py
@@ -726,7 +726,7 @@ def test_oneof_options():
     assert list(oneof.options()) == expected

     oneof = validate.OneOf([1, 2], ["one", "two", "three"])
-    expected = [("1", "one"), ("2", "two"), ("", "three")]
+    expected = [("1", "one"), ("2", "two")]
     assert list(oneof.options()) == expected

     oneof = validate.OneOf([1, 2])

```
