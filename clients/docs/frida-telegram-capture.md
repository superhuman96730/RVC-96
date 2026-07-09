# Frida: Telegram tgcalls audio capture path research

Telegram voice calls capture the microphone in native code via **tgcalls (WebRTC fork)**. Use **Frida to identify capture APIs** before LSPosed native hooks.

## Prerequisites

- Rooted test device (Magisk)
- Frida on PC: `pip install frida-tools`
- Deploy `frida-server` binary for device ABI to `/data/local/tmp`

```bash
adb push frida-server /data/local/tmp/
adb shell chmod 755 /data/local/tmp/frida-server
adb shell su -c /data/local/tmp/frida-server &
```

## 1. Record Telegram version

```bash
adb shell dumpsys package org.telegram.messenger | findstr versionName
adb shell dumpsys package org.telegram.messenger | findstr versionCode
```

Add an entry to `clients/android/inject-lsposed/src/main/assets/telegram_hooks.json`.

## 2. Enumerate loaded audio libraries

During a call:

```javascript
// frida_scripts/list_modules.js
Java.perform(function () {
  Process.enumerateModules().filter(function (m) {
    return /audio|aaudio|tgcall|jingle|webrtc|opensles/i.test(m.name);
  }).forEach(function (m) {
    console.log(m.name, m.base, m.size);
  });
});
```

```bash
frida -U -n org.telegram.messenger -l frida_scripts/list_modules.js
```

**Expected modules**: `libtgcalls.so`, `libjingle_peerconnection_so.so`, `libaaudio.so`, `libOpenSLES.so`

## 3. Java AudioRecord usage

```javascript
// frida_scripts/hook_audiorecord.js
Java.perform(function () {
  var AR = Java.use("android.media.AudioRecord");
  ["read", "read", "read"].forEach(function () {}); // overloads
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
```

- **No logs** → Java path unused → native hook required
- **Logs present** → LSPosed Java hook (PoC 3-A) viable

## 4. AAudioStream_read hook

```javascript
// frida_scripts/hook_aaudio.js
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
```

## 5. OpenSLES record callback

```javascript
// frida_scripts/hook_opensles.js
// SLAndroidSimpleBufferQueueItf Enqueue — record path uses buffer queue callbacks
var enqueue = Module.findExportByName("libOpenSLES.so", "SLAndroidSimpleBufferQueue_Enqueue");
if (enqueue) {
  Interceptor.attach(enqueue, {
    onEnter: function (args) {
      console.log("[OpenSLES Enqueue] called");
    }
  });
}
```

## 6. Collect call stack (right after call starts)

```javascript
// frida_scripts/backtrace_on_read.js
// AAudio hook onEnter:
//   console.log(Thread.backtrace(this.context, Backtracer.ACCURATE).map(DebugSymbol.fromAddress).join("\n"));
```

Record `libtgcalls.so` offsets from the stack → add to `telegram_hooks.json` native section.

## 7. Version matrix template

`telegram_hooks.json` example:

```json
{
  "telegram_version": "11.1.0",
  "version_code": 51400,
  "capture_path": "native_aaudio",
  "hooks": {
    "native": ["AAudioStream_read"],
    "libraries": ["libtgcalls.so"],
    "offsets": {}
  }
}
```

## 8. Frida → LSPosed migration

1. Confirm **actually called symbols** in Frida
2. Add ShadowHook/Dobby PLT hook in `inject-lsposed/src/main/jni/native_hook.cpp` (PoC is stub)
3. In hook callback, call `InjectRingBuffer.readBytes()` via JNI
4. Enable module only for matching Telegram `version_code`

## Script locations

PoC scripts in the repo:

```
clients/android/docs/frida_scripts/
  list_modules.js
  hook_audiorecord.js
  hook_aaudio.js
  hook_opensles.js
```

## Notes

- Frida detection: Telegram may detect debugger/Frida → use test builds or older versions
- Results are **device and version specific**; re-collect after each OTA
