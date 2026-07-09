# PC VB-Cable → Telegram Desktop (no-root baseline)

Run RVC inference on a GPU PC and route converted audio on a call PC into Telegram Desktop’s microphone via **VB-Audio Virtual Cable**. Use this baseline to verify end-to-end behavior before the Android root inject PoC.

## Prerequisites

1. **GPU PC**: [`tools/rvc_stream_server.py`](../../tools/rvc_stream_server.py) with model (.pth) + index
2. **Call PC**: microphone + speakers, [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) installed
3. **Telegram Desktop** on the call PC
4. Both PCs on the **same LAN**, or reachable via public IP with firewall open

## Step 1 — Start server on GPU PC

```bat
go-rvc-server.bat
```

Or low-latency profile for calls:

```bat
python tools/rvc_stream_server.py --host 0.0.0.0 --port 6051 --profile telegram
```

## Step 2 — Run client on call PC

List audio devices:

```bat
python tools/rvc_stream_client.py --list-devices
```

Telegram inject (VB-Cable output + low block_time):

```bat
go-rvc-telegram-pc.bat
```

Manual example:

```bat
python tools/rvc_stream_client.py ^
  --host 192.168.0.10 --port 6051 ^
  --input "Microphone" ^
  --output "CABLE Input" ^
  --block-time 0.2 ^
  --pitch 0 --index-rate 0.4
```

## Step 3 — Telegram Desktop microphone

1. Telegram → **Settings → Advanced → Call settings** (or Windows sound settings)
2. **Microphone** = `CABLE Output (VB-Audio Virtual Cable)`
3. **Speaker** = real headset/speakers (not CABLE Output)

Windows sound settings:

- **Recording**: `CABLE Output` level should move when the client sends converted audio
- **Playback**: `CABLE Input` is the client output target

## Step 4 — Verification checklist

| # | Check | Expected |
|---|--------|----------|
| 1 | `curl http://GPU_PC:6051/health` | `{"status":"ok","busy":false}` |
| 2 | Client connected | `Ready: sample_rate=... block_frame=...` |
| 3 | CABLE Output meter | Moves when you speak |
| 4 | Telegram test call/recording | Remote party hears **converted voice** |
| 5 | `infer_ms` / `dropped_blocks` | dropped ≈ 0 if no cutouts |

## Step 5 — Latency and quality tuning

Recommended for Telegram calls (`--profile telegram` or client `--block-time 0.2`):

| Parameter | Value | Reason |
|-----------|-------|--------|
| block_time | 0.15 ~ 0.25 | Lower mouth-to-ear delay |
| crossfade_time | 0.06 | Smoother block boundaries |
| f0method | rmvpe (GPU) | Quality on GTX 1060 class GPUs |
| index_rate | 0.3 ~ 0.4 | VRAM/speed balance |

Latency measurement:

```bat
python tools/latency_probe.py --host 192.168.0.10 --port 6051
```

## Troubleshooting

- **No CABLE device**: Reinstall VB-Cable; run `--list-devices` for exact names
- **Remote hears original voice**: Telegram mic is not set to CABLE Output
- **Cutouts**: `dropped_blocks` rising → increase `block_time` or lower `index_rate`
- **Echo**: Speaker feeds back into mic → use a headset

## Relation to Android experimental track

This PC path uses the **same RVC server and protocol** as Android `RvcInjectorApp` + LSPosed inject. If PC Telegram inject is stable, only the **inject layer (rooting)** needs extra validation on Android.
