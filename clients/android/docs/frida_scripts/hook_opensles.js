var enqueue = Module.findExportByName("libOpenSLES.so", "SLAndroidSimpleBufferQueue_Enqueue");
if (enqueue) {
  Interceptor.attach(enqueue, {
    onEnter: function () {
      console.log("[OpenSLES Enqueue] called");
    }
  });
} else {
  console.log("SLAndroidSimpleBufferQueue_Enqueue not found");
}
