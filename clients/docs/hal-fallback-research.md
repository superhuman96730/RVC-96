# HAL / audioserver Zygisk fallback (연구용, 1기기 PoC)

Java/네이티브 앱 후킹이 실패할 때 **AudioFlinger / HAL** 수준에서 입력을 대체하는 최후 수단입니다. **범용 제품화 불가**, 단일 테스트 기기 PoC만 대상.

## 접근 3-C 요약

| 방법 | 설명 | 전제 |
|------|------|------|
| **snd-aloop** | 커널 loopback 장치를 가상 마이크로 등록 | 커널에 `snd-aloop` 모듈 또는 빌드 가능 |
| **audioserver inject** | `AudioFlinger::RecordThread` read 경로에서 PCM 교체 | Zygisk .so inject, Android 버전별 심볼 |
| **HAL module** | vendor `audio.primary.*.so` proxy | SoC·OEM별, 소스/바이너리 필요 |

## snd-aloop Magisk 모듈 (PoC 스켈레ton)

```
clients/android/docs/hal_poc/
  magisk-snd-aloop/
    module.prop
    service.sh
    post-fs-data.sh
```

**service.sh** (개념):

```sh
#!/system/bin/sh
# Load loopback if kernel supports it
modprobe snd-aloop 2>/dev/null || insmod /vendor/lib/modules/snd-aloop.ko
# Requires matching ALSA/tinyalsa userspace on device — often absent on phones
```

**현실**: 대부분 상용 폰은 `snd-aloop` 미포함, `/dev/snd/*` 비노출 → **실패 가능성 높음**.

## audioserver Zygisk inject (개념)

```mermaid
flowchart TB
    TG[Telegram RecordThread client]
    AF[AudioFlinger]
    Zygisk[Zygisk inject lib]
    SHM[RVC SharedMemory ring]
    TG --> AF
    Zygisk -->|hook RecordThread read| AF
    SHM --> Zygisk
```

1. Magisk Zygisk 모듈로 `libaudioclient.so` 또는 `audioserver` 프로세스에 `.so` 주입
2. `RecordThread::threadLoop()` 또는 `AudioRecord::read` binder 경로 후킹 (ShadowHook)
3. IPC: LSPosed와 동일 `IpcProtocol` SHM (`/dev/socket/rvc_inject_ctrl` + fd pass)
4. **UID 필터**: `org.telegram.messenger` RECORD만 교체 (다른 앱 마이크는 원본 유지)

**위험**: audioserver 크래시 → 전 기기 무음; **복구 = Magisk safe mode**.

## PoC 체크리스트 (1기기)

- [ ] `adb shell lsmod | grep snd` — loopback 존재 여부
- [ ] `adb shell ps -A | grep audioserver` — PID 확인
- [ ] Frida attach audioserver (SELinux 허용 시) — RecordThread 심볼 존재 확인
- [ ] Zygisk inject stub: 로그만 (`LOGI RecordThread`) → 크래시 없음 확인
- [ ] SHM PCM swap → Telegram 통화 10초 테스트

## 권고

1. **PC VB-Cable** (`clients/docs/pc-vbcable-telegram.md`) — 루팅 없이 동일 목표
2. **LSPosed Java/native hook** — 기기 범위 더 넓음
3. **HAL PoC** — 위 둘 실패 + 전용 테스트 기기 있을 때만

본 저장소에는 `native_hook.cpp` stub과 Frida 조사 문서만 포함; audioserver inject 바이너리는 **기기별 수동 개발** 영역.

## Magisk 모듈 skeleton

```
clients/android/docs/hal_poc/magisk-rvc-audio/
  module.prop          # id=rvc_audio_poc
  zygisk/              # placeholder for future .so
  README.txt           # "not built by default"
```

실제 `.so` 빌드는 NDK + 기기별 `audioserver` 심볼 테이블 필요 → 자동화하지 않음.
