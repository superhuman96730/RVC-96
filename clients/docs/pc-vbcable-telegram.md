# PC VB-Cable → Telegram Desktop (루팅 없는 기준선)

GPU PC에서 RVC 추론을 돌리고, 통화용 PC에서 **VB-Audio Virtual Cable**로 변조 음성을 Telegram Desktop 마이크에 주입하는 경로입니다. Android 루팅 주입 PoC 전에 **end-to-end 동작을 검증**하는 기준선입니다.

## 사전 준비

1. **GPU PC**: [`tools/rvc_stream_server.py`](../../tools/rvc_stream_server.py) 실행 가능, 모델(.pth) + index 준비
2. **통화 PC**: 마이크 + 스피커, [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) 설치
3. **Telegram Desktop** 설치 (통화 PC)
4. 두 PC가 **같은 LAN**에 있어야 함

## 1단계 — GPU PC에서 서버 실행

```bat
go-rvc-server.bat
```

또는 Telegram/통화용 저지연 프로필:

```bat
runtime\python.exe tools\rvc_stream_server.py --host 0.0.0.0 --port 8765 --profile telegram
```

## 2단계 — 통화 PC에서 클라이언트 실행

장치 목록 확인:

```bat
runtime\python.exe tools\rvc_stream_client.py --list-devices
```

Telegram 주입용 (VB-Cable 출력 + 저지연 block_time):

```bat
go-rvc-telegram-pc.bat
```

수동 실행 예:

```bat
runtime\python.exe tools\rvc_stream_client.py ^
  --host 192.168.0.10 --port 8765 ^
  --input "Microphone" ^
  --output "CABLE Input" ^
  --block-time 0.2 ^
  --pitch 0 --index-rate 0.4
```

## 3단계 — Telegram Desktop 마이크 설정

1. Telegram → **Settings → Advanced → Call settings** (또는 시스템 설정)
2. **Microphone** = `CABLE Output (VB-Audio Virtual Cable)`
3. **Speaker** = 실제 스피커/헤드셋 (CABLE Output이 아님)

Windows 사운드 설정에서도 확인:

- **Recording** 탭: `CABLE Output` 레벨이 움직이는지 (클라이언트가 변조음을 보낼 때)
- **Playback** 탭: `CABLE Input`은 클라이언트 출력 대상

## 4단계 — 검증 체크리스트

| # | 확인 | 기대 결과 |
|---|------|-----------|
| 1 | `curl http://GPU_PC:8765/health` | `{"status":"ok","busy":false}` |
| 2 | 클라이언트 연결 | `Ready: sample_rate=... block_frame=...` |
| 3 | CABLE Output 레벨 | 말할 때 미터 반응 |
| 4 | Telegram 테스트 녹음/통화 | 상대가 **변조 음색** 수신 |
| 5 | `infer_ms` / `dropped_blocks` | cutout 없으면 dropped=0 근처 |

## 5단계 — 지연·품질 튜닝

Telegram 통화용 권장값 (`--profile telegram` 또는 클라이언트 `--block-time 0.2`):

| 파라미터 | 값 | 이유 |
|----------|-----|------|
| block_time | 0.15 ~ 0.25 | mouth-to-ear 지연 감소 |
| crossfade_time | 0.06 | 블록 경계 아티팩트 완화 |
| f0method | rmvpe (GPU) | GTX 1060에서 품질 |
| index_rate | 0.3 ~ 0.4 | VRAM·속도 균형 |

지연 측정:

```bat
runtime\python.exe tools\latency_probe.py --host 192.168.0.10 --port 8765
```

## 문제 해결

- **CABLE 장치 없음**: VB-Cable 재설치, `--list-devices`로 정확한 이름 확인
- **상대가 원본 목소리**: Telegram 마이크가 CABLE Output이 아닌 실제 마이크로 설정됨
- **끊김**: `dropped_blocks` 증가 → block_time 올리거나 index_rate 낮춤
- **에코**: 스피커 출력이 마이크로 피드백 → 헤드셋 사용

## Android 실험 트랙과의 관계

이 PC 경로는 Android `RvcInjectorApp` + LSPosed 주입과 **동일한 RVC 서버·프로토콜**을 사용합니다. PC에서 Telegram 주입이 안정적이면, Android 쪽은 **주입 계층(루팅)**만 추가로 검증하면 됩니다.
