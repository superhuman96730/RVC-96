# Telegram 마이크 주입 PoC — 설치·검증 가이드

실험 트랙: **루팅 + LSPosed + RvcInjectorApp + inject-lsposed 모듈**. 동작 보장 없음.

## 구성요소

| 컴포넌트 | 경로 | 역할 |
|----------|------|------|
| GPU 서버 | `tools/rvc_stream_server.py --profile telegram` | RVC 추론 |
| PC 기준선 | `clients/docs/pc-vbcable-telegram.md` | VB-Cable → Telegram Desktop |
| Injector 앱 | `clients/android/app` | 마이크 캡처, WS, SHM ring |
| IPC 공유 | `clients/android/inject-common` | SharedMemory + Unix socket |
| LSPosed 모듈 | `clients/android/inject-lsposed` | AudioRecord / native 후킹 |

## Android 빌드

1. Android Studio에서 `clients/android` 열기
2. `:app` → RvcInjector APK 설치
3. `:inject-lsposed` → LSPosed 모듈 APK 설치
4. LSPosed Manager → 모듈 활성 → **Telegram** (`org.telegram.messenger`) 스코프

## 루팅 스택

1. 부트로더 언락 (기기별)
2. [Magisk](https://github.com/topjohnwu/Magisk) 설치
3. [LSPosed](https://github.com/LSPosed/LSPosed) (Zygisk) 설치
4. Telegram **자동 업데이트 끄기** (네이티브 후킹 버전 pin)

## 실행 순서

1. GPU PC: `go-rvc-server-telegram.bat`
2. 폰: **RvcInjector** 실행 → 서버 IP → **Start** → **Telegram inject ON**
3. Telegram 음성통화 시작
4. UI에서 `infer_ms`, `dropped_blocks`, `inject underruns` 확인

## 검증 단계 (L0–L4)

| 단계 | 방법 | 성공 기준 |
|------|------|-----------|
| L0 | LSPosed 로그 | `RVC Inject: loading for org.telegram.messenger` |
| L1 | Java hook + 테스트 앱 | 고정 톤/변조음 출력 |
| L2 | RVC loopback | Injector → 서버 → SHM → hook |
| L3 | Telegram 1:1 | 상대가 변조 음색 수신 |
| L4 | `latency_probe.py` | median &lt; 400 ms |

## 롤백

LSPosed에서 Telegram 스코프 해제 → 일반 마이크 복구.

## 관련 문서

- [Frida 캡처 경로 조사](frida-telegram-capture.md)
- [HAL fallback 연구](hal-fallback-research.md)
- [PC VB-Cable 기준선](pc-vbcable-telegram.md)
