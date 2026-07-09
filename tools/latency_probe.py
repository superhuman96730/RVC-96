"""Measure RVC stream round-trip latency (mouth-to-ear proxy).

Captures a short impulse-like tone burst, sends it through the server,
measures when the converted block returns. Useful for tuning block_time
for Telegram / low-latency profiles.

Usage:
    python tools/latency_probe.py --host 127.0.0.1 --port 8765
"""

import argparse
import asyncio
import os
import sys
import time

now_dir = os.getcwd()
sys.path.append(now_dir)

import numpy as np

from tools import stream_protocol as proto


async def probe(args):
    start_params = {
        "pitch": args.pitch,
        "index_rate": args.index_rate,
        "block_time": args.block_time,
        "crossfade_time": args.crossfade_time,
    }
    if args.f0method:
        start_params["f0method"] = args.f0method

    ws, uri = await proto.connect_stream(
        args.host,
        args.port,
        allow_local_fallback=args.local_fallback,
    )
    try:
        await ws.send(
            proto.encode_message(
                proto.MSG_HELLO, client="latency-probe", version=proto.PROTOCOL_VERSION
            )
        )
        await ws.send(proto.encode_message(proto.MSG_START, **start_params))

        block_frame = None
        sample_rate = None
        while block_frame is None:
            msg_raw = await ws.recv()
            if isinstance(msg_raw, bytes):
                continue
            msg = proto.decode_message(msg_raw)
            if msg["type"] == proto.MSG_READY:
                block_frame = int(msg["block_frame"])
                sample_rate = int(msg["sample_rate"])
            elif msg["type"] == proto.MSG_ERROR:
                raise RuntimeError(msg.get("message"))

        block_ms = 1000.0 * block_frame / sample_rate
        print(f"Ready: sr={sample_rate} block_frame={block_frame} ({block_ms:.0f} ms/block)")

        # Warm-up: a few silent blocks so the pipeline is primed.
        silence = np.zeros(block_frame, dtype=np.float32)
        for _ in range(3):
            await ws.send(proto.encode_audio(silence))
            await ws.recv()

        # Impulse block: spike at start for correlation.
        impulse = np.zeros(block_frame, dtype=np.float32)
        impulse[0] = 1.0
        impulse[1] = 0.5
        t0 = time.perf_counter()
        await ws.send(proto.encode_audio(impulse))

        latencies = []
        for _ in range(args.rounds):
            t_send = time.perf_counter()
            await ws.send(proto.encode_audio(silence))
            while True:
                raw = await ws.recv()
                if isinstance(raw, bytes):
                    t_recv = time.perf_counter()
                    latencies.append((t_recv - t_send) * 1000.0)
                    break

        await ws.send(proto.encode_message(proto.MSG_STOP))

        arr = np.array(latencies)
        print(f"Connected via {uri}")
        print(f"Round-trip over {args.rounds} blocks:")
        print(f"  min={arr.min():.1f} ms  median={np.median(arr):.1f} ms  max={arr.max():.1f} ms")
        print(f"  block_time contribution ≈ {block_ms:.0f} ms (one-way processing budget)")
        target = args.target_ms
        if np.median(arr) > target:
            print(f"  WARNING: median {np.median(arr):.0f} ms exceeds target {target} ms for calls")
        else:
            print(f"  OK: within target {target} ms for calls")
    finally:
        await ws.close()


def parse_args():
    p = argparse.ArgumentParser(description="RVC stream latency probe")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=proto.DEFAULT_PORT)
    p.add_argument("--block-time", type=float, default=0.2)
    p.add_argument("--crossfade-time", type=float, default=0.06)
    p.add_argument("--f0method", default="")
    p.add_argument("--pitch", type=int, default=0)
    p.add_argument("--index-rate", type=float, default=0.3)
    p.add_argument("--rounds", type=int, default=10)
    p.add_argument(
        "--local-fallback",
        action="store_true",
        help="Retry 127.0.0.1 when the requested host is unreachable (dev tunnel)",
    )
    p.add_argument(
        "--target-ms",
        type=float,
        default=400.0,
        help="Target mouth-to-ear budget for voice calls",
    )
    return p.parse_args()


def main():
    asyncio.run(probe(parse_args()))


if __name__ == "__main__":
    main()
