# HAL / audioserver Zygisk fallback (research, single-device PoC)

Last resort when Java/native app hooks fail: replace input at **AudioFlinger / HAL** level. **Not suitable for general productization** — single test device PoC only.

## Approach 3-C summary

| Method | Description | Prerequisite |
|--------|-------------|--------------|
| **snd-aloop** | Register kernel loopback as virtual mic | `snd-aloop` module or buildable kernel |
| **audioserver inject** | Replace PCM on `AudioFlinger::RecordThread` read path | Zygisk .so inject, per-Android symbols |
| **HAL module** | Vendor `audio.primary.*.so` proxy | Per SoC/OEM source or binary |

## snd-aloop Magisk module (PoC skeleton)

```
clients/android/docs/hal_poc/
  magisk-snd-aloop/
    module.prop
    service.sh
    post-fs-data.sh
```

**service.sh** (concept):

```sh
#!/system/bin/sh
# Load loopback if kernel supports it
modprobe snd-aloop 2>/dev/null || insmod /vendor/lib/modules/snd-aloop.ko
# Requires matching ALSA/tinyalsa userspace on device — often absent on phones
```

**Reality**: Most retail phones lack `snd-aloop` and do not expose `/dev/snd/*` → **high failure rate**.

## audioserver Zygisk inject (concept)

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

1. Magisk Zygisk module injects `.so` into `libaudioclient.so` or `audioserver`
2. Hook `RecordThread::threadLoop()` or `AudioRecord::read` binder path (ShadowHook)
3. IPC: same `IpcProtocol` SHM as LSPosed (`/dev/socket/rvc_inject_ctrl` + fd pass)
4. **UID filter**: replace RECORD only for `org.telegram.messenger` (other apps keep original mic)

**Risk**: audioserver crash → device-wide silence; **recovery = Magisk safe mode**.

## PoC checklist (one device)

- [ ] `adb shell lsmod | grep snd` — loopback present?
- [ ] `adb shell ps -A | grep audioserver` — confirm PID
- [ ] Frida attach audioserver (if SELinux allows) — RecordThread symbols exist?
- [ ] Zygisk inject stub: log only (`LOGI RecordThread`) → no crash
- [ ] SHM PCM swap → 10 s Telegram call test

## Recommendations

1. **PC VB-Cable** (`clients/docs/pc-vbcable-telegram.md`) — same goal without root
2. **LSPosed Java/native hook** — wider device coverage
3. **HAL PoC** — only when both above fail and you have a dedicated test device

This repo includes `native_hook.cpp` stub and Frida research docs only; audioserver inject binaries are **per-device manual development**.

## Magisk module skeleton

```
clients/android/docs/hal_poc/magisk-rvc-audio/
  module.prop          # id=rvc_audio_poc
  zygisk/              # placeholder for future .so
  README.txt           # "not built by default"
```

Building the actual `.so` needs NDK + per-device `audioserver` symbol tables → not automated.
