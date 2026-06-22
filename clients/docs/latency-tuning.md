# Latency tuning for Telegram / Android inject

## Server profile `telegram`

`tools/rvc_stream_server.py --profile telegram` applies:

| Parameter | Default | Telegram profile |
|-----------|---------|------------------|
| block_time | 0.35 | **0.2** |
| crossfade_time | 0.08 | **0.06** |
| extra_time | 1.5 | **1.0** |

Launch: `go-rvc-server-telegram.bat`

Clients can override via `start` message (`block_time`, `crossfade_time`). Android app sends `StreamProtocol.startParamsTelegram()`.

## Client overrides

PC Telegram:

```bat
go-rvc-telegram-pc.bat
```

Manual sweep:

```bat
runtime\python.exe tools\latency_probe.py --host GPU_IP --block-time 0.15
runtime\python.exe tools\latency_probe.py --host GPU_IP --block-time 0.2
runtime\python.exe tools\latency_probe.py --host GPU_IP --block-time 0.25
```

## Target

- **mouth-to-ear proxy** (round-trip block latency): median **&lt; 400 ms**
- If `dropped_blocks` rises: increase `block_time` by 0.05
- If latency too high: decrease `block_time` or `index_rate`

## Android prebuffer

`ConvertedRingBuffer` waits **3 converted blocks** before writing to SHM (inject underrun prevention). Adds ~`3 * block_time` one-time startup delay.

## Metrics

| Metric | Source | Action if bad |
|--------|--------|----------------|
| infer_ms | server stats | lower index_rate, faster f0 |
| dropped_blocks | server stats | increase block_time |
| inject underruns | SHM header | increase prebuffer, check Wi-Fi |
