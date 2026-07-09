# RVC Android Inject (experimental)

## Modules

- **app** — RvcInjectorApp (WebSocket client, mic capture, SHM producer)
- **inject-common** — IPC protocol, SharedMemory ring buffer
- **inject-lsposed** — Xposed module (AudioRecord + native hook stub)

## Build

Open `clients/android` in Android Studio (AGP 8.2, JDK 17, minSdk 27).

```bash
./gradlew :app:assembleDebug :inject-lsposed:assembleDebug
```

## Docs

- [Telegram inject PoC](../docs/telegram-inject-poc.md)
- [Frida capture research](../docs/frida-telegram-capture.md)
- [HAL fallback](../docs/hal-fallback-research.md)
- [PC VB-Cable baseline](../docs/pc-vbcable-telegram.md)

## Server

GPU PC:

```bat
go-rvc-server-telegram.bat
```

Uses `--profile telegram` (block_time=0.2, crossfade_time=0.06).
