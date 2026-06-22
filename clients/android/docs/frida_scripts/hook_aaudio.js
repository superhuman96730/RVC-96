var sym = Module.findExportByName("libaaudio.so", "AAudioStream_read");
if (sym) {
  Interceptor.attach(sym, {
    onEnter: function (args) {
      this.numFrames = args[2].toInt32();
    },
    onLeave: function (ret) {
      console.log("[AAudioStream_read] frames=" + this.numFrames + " ret=" + ret);
    }
  });
} else {
  console.log("AAudioStream_read not found");
}
