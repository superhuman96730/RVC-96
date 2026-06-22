# Frida: Telegram tgcalls 오디오 캡처 경로 조사

Telegram 음성통화는 **tgcalls (WebRTC fork)** 로 네이티브에서 마이크를 캡처합니다. LSPosed native hook 전에 **Frida로 캡처 API를 식별**합니다.

## 사전 준비

- 루팅된 테스트 기기 (Magisk)
- PC에 Frida: `pip install frida-tools`
- `frida-server` 바이너리를 기기 ABI에 맞게 `/data/local/tmp`에 배포

```bash
adb push frida-server /data/local/tmp/
adb shell chmod 755 /data/local/tmp/frida-server
adb shell su -c /data/local/tmp/frida-server &
```

## 1. Telegram 버전 기록

```bash
adb shell dumpsys package org.telegram.messenger | findstr versionName
adb shell dumpsys package org.telegram.messenger | findstr versionCode
```

`clients/android/inject-lsposed/src/main/assets/telegram_hooks.json` 에 항목 추가.

## 2. 로드된 오디오 라이브러리 열거

통화 중:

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

**기대 모듈**: `libtgcalls.so`, `libjingle_peerconnection_so.so`, `libaaudio.so`, `libOpenSLES.so`

## 3. Java AudioRecord 사용 여부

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

- **로그 없음** → Java 경로 미사용 → native hook 필요
- **로그 있음** → LSPosed Java hook (PoC 3-A) 가능

## 4. AAudioStream_read 후킹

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

## 5. OpenSLES Record callback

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

## 6. call stack 수집 (통화 시작 직후)

```javascript
// frida_scripts/backtrace_on_read.js
// AAudio hook onEnter:
//   console.log(Thread.backtrace(this.context, Backtracer.ACCURATE).map(DebugSymbol.fromAddress).join("\n"));
```

스택에 `libtgcalls.so` 오프셋을 기록 → `telegram_hooks.json` native 섹션에 추가.

## 7. 버전 매트릭스 템플릿

`telegram_hooks.json` 예:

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

## 8. Frida → LSPosed 이관

1. Frida에서 **실제 호출되는 심볼** 확인
2. `inject-lsposed/src/main/jni/native_hook.cpp` 에 ShadowHook/Dobby PLT hook 추가 (PoC는 stub)
3. hook 콜백에서 `InjectRingBuffer.readBytes()` JNI 호출
4. 동일 Telegram `version_code` 에서만 모듈 활성화

## 스크립트 위치

프로젝트에 PoC 스크립트 포함:

```
clients/android/docs/frida_scripts/
  list_modules.js
  hook_audiorecord.js
  hook_aaudio.js
  hook_opensles.js
```

## 주의

- Frida 탐지: Telegram이 디버거/Frida 감지할 수 있음 → 테스트 빌드·구버전 사용
- 조사 결과는 **기기·버전 종속**; OTA마다 재수집 필요
