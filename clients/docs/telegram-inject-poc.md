# Telegram microphone inject PoC — setup and validation

Experimental track: **root + LSPosed + RvcInjectorApp + inject-lsposed module**. No guarantee of operation.

## Components

| Component | Path | Role |
|-----------|------|------|
| GPU server | `tools/rvc_stream_server.py --profile telegram` | RVC inference |
| PC baseline | `clients/docs/pc-vbcable-telegram.md` | VB-Cable → Telegram Desktop |
| Injector app | `clients/android/app` | Mic capture, WebSocket, SHM ring |
| IPC shared | `clients/android/inject-common` | SharedMemory + Unix socket |
| LSPosed module | `clients/android/inject-lsposed` | AudioRecord / native hooks |

## Android build

1. Open `clients/android` in Android Studio
2. Install `:app` → RvcInjector APK
3. Install `:inject-lsposed` → LSPosed module APK
4. LSPosed Manager → enable module → scope **Telegram** (`org.telegram.messenger`)

## Root stack

1. Unlock bootloader (device-specific)
2. Install [Magisk](https://github.com/topjohnwu/Magisk)
3. Install [LSPosed](https://github.com/LSPosed/LSPosed) (Zygisk)
4. Disable Telegram **auto-update** (pin native hook version)

## Run order

1. GPU PC: `go-rvc-server-telegram.bat`
2. Phone: open **RvcInjector** → server IP → **Start** → **Telegram inject ON**
3. Start Telegram voice call
4. Check UI: `infer_ms`, `dropped_blocks`, `inject underruns`

## Validation stages (L0–L4)

| Stage | Method | Success criteria |
|-------|--------|------------------|
| L0 | LSPosed log | `RVC Inject: loading for org.telegram.messenger` |
| L1 | Java hook + test app | Fixed tone / converted audio output |
| L2 | RVC loopback | Injector → server → SHM → hook |
| L3 | Telegram 1:1 | Remote party hears converted voice |
| L4 | `latency_probe.py` | median &lt; 400 ms |

## Rollback

Disable Telegram scope in LSPosed → normal microphone restored.

## Related docs

- [Frida capture path research](frida-telegram-capture.md)
- [HAL fallback research](hal-fallback-research.md)
- [PC VB-Cable baseline](pc-vbcable-telegram.md)
