# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/src/marshmallow/fields.py b/src/marshmallow/fields.py
index 5d3d64a..65ac3d7 100644
--- a/src/marshmallow/fields.py
+++ b/src/marshmallow/fields.py
@@ -2065,10 +2065,12 @@ class Constant(Field[_ContantT]):
     _CHECK_ATTRIBUTE = False

     def __init__(self, constant: _ContantT, **kwargs: Unpack[_BaseFieldKwargs]):
+        if constant is None:
+            kwargs.setdefault("allow_none", True)
+        kwargs.setdefault("load_default", constant)
+        kwargs.setdefault("dump_default", constant)
         super().__init__(**kwargs)
         self.constant = constant
-        self.load_default = constant
-        self.dump_default = constant

     def _serialize(self, value, *args, **kwargs) -> _ContantT:
         return self.constant

```
