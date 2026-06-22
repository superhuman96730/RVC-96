Java.perform(function () {
  var AR = Java.use("android.media.AudioRecord");
  AR.read.overload("[B", "int", "int").implementation = function (b, off, len) {
    var n = this.read(b, off, len);
    console.log("[AudioRecord.read bytes] len=" + len + " ret=" + n);
    return n;
  };
  AR.read.overload("java.nio.ByteBuffer", "int").implementation = function (bb, len) {
    var n = this.read(bb, len);
    console.log("[AudioRecord.read BB] len=" + len + " ret=" + n);
    return n;
  };
});
