# sherpa-onnx (the wake words): its native code reads its configs' fields and
# calls its classes by name, and its AAR brings no rules of its own
-keep class com.k2fsa.sherpa.onnx.** { *; }
