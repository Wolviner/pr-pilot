# (no PR drafted)

status: give_up



## Diff

```diff
diff --git a/patch.diff b/patch.diff
new file mode 100644
index 0000000..d338755
--- /dev/null
+++ b/patch.diff
@@ -0,0 +1,16 @@
+diff --git a/src/marshmallow/fields.py b/src/marshmallow/fields.py
+index f1d6655..b081b4b 100644
+--- a/src/marshmallow/fields.py
++++ b/src/marshmallow/fields.py
+@@ -2074,9 +2074,9 @@ class Constant(Field[_ContantT]):
+     _CHECK_ATTRIBUTE = False
+
+     def __init__(self, constant: _ContantT, **kwargs: Unpack[_BaseFieldKwargs]):
+-        kwargs["dump_default"] = constant
+         super().__init__(**kwargs)
+-        self.load_default = constant
++        kwargs["load_default"] = constant
++        kwargs["dump_default"] = constant
+         self.constant = constant
+
+     def _serialize(self, value, *args, **kwargs) -> _ContantT:
diff --git a/src/marshmallow/fields.py b/src/marshmallow/fields.py
index b081b4b..94b6671 100644
--- a/src/marshmallow/fields.py
+++ b/src/marshmallow/fields.py
@@ -2074,9 +2074,13 @@ class Constant(Field[_ContantT]):
     _CHECK_ATTRIBUTE = False

     def __init__(self, constant: _ContantT, **kwargs: Unpack[_BaseFieldKwargs]):
-        kwargs["load_default"] = constant
-        kwargs["dump_default"] = constant
-        super().__init__(**kwargs)
+        if kwargs.get("required") is True:
+            # Constant fields with required=True shouldn't trigger the Field.__init__ check for load_default
+            kwargs.pop("required")
+            super().__init__(load_default=constant, dump_default=constant, **kwargs)
+            self.required = True
+        else:
+            super().__init__(load_default=constant, dump_default=constant, **kwargs)
         self.constant = constant

     def _serialize(self, value, *args, **kwargs) -> _ContantT:

```
