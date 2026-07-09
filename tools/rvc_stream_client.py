"""RVC realtime streaming client (CLI).

Runs on a lightweight PC with no GPU. Captures the local microphone, streams
audio to the GPU PC running ``rvc_stream_server.py``, and plays the converted
audio back out a chosen device (e.g. "CABLE Input" for routing into a call
app). No torch/fairseq required here.

Example:
    python tools/rvc_stream_client.py --host 192.168.0.10 --port 8765 \
        --input "Microphone" --output "CABLE Input" --pitch 2 --index-rate 0.4
"""

import argparse
import asyncio
import collections
import os
import queue
import sys
import threading

now_dir = os.getcwd()
sys.path.append(now_dir)

import numpy as np
import sounddevice as sd
import websockets

from tools import stream_protocol as proto


def printt(strr, *args):
    if len(args) == 0:
        print(strr)
    else:
        print(strr % args)


def find_device(name: str, kind: str) -> int | None:
    """Resolve a device index by case-insensitive name substring.

    ``kind`` is 'input' or 'output'. Returns None to use the system default.
    """
    if not name:
        return None
    name_l = name.lower()
    want_in = kind == "input"
    for idx, dev in enumerate(sd.query_devices()):
        channels = dev["max_input_channels"] if want_in else dev["max_output_channels"]
        if channels > 0 and name_l in dev["name"].lower():
            return idx
    raise ValueError(f"No {kind} device matching '{name}'")


class AudioBridge:
    """Glues the PortAudio callbacks to the network loop.

    - Microphone input blocks go into a thread-safe send queue.
    - Converted blocks from the network sit in a small jitter buffer; the
      output callback pops one per block, replaying the last good block when
      the buffer underruns (instead of clicking with silence).
    """

    def __init__(self, block_frame: int, sample_rate: int, out_channels: int):
        self.block_frame = block_frame
        self.sample_rate = sample_rate
        self.out_channels = out_channels
        self.send_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=8)
        self._recv = collections.deque(maxlen=8)
        self._recv_lock = threading.Lock()
        self._last_out = np.zeros(block_frame, dtype=np.float32)

    def input_callback(self, indata, frames, time_info, status):
        if status:
            printt("Input status: %s", status)
        mono = indata[:, 0].astype(np.float32, copy=True)
        try:
            self.send_queue.put_nowait(mono)
        except queue.Full:
            # Network behind; drop oldest to stay realtime.
            try:
                self.send_queue.get_nowait()
                self.send_queue.put_nowait(mono)
            except queue.Empty:
                pass

    def output_callback(self, outdata, frames, time_info, status):
        if status:
            printt("Output status: %s", status)
        with self._recv_lock:
            block = self._recv.popleft() if self._recv else None
        if block is None or block.shape[0] != self.block_frame:
            block = self._last_out
        else:
            self._last_out = block
        if self.out_channels == 1:
            outdata[:] = block[:, np.newaxis]
        else:
            outdata[:] = np.repeat(block[:, np.newaxis], self.out_channels, axis=1)

    def push_output(self, block: np.ndarray):
        with self._recv_lock:
            self._recv.append(block)


async def run_client(args):
    primary_uri = proto.stream_uri(args.host, args.port)
    printt("Connecting to %s", primary_uri)
    ws, uri = await proto.connect_stream(
        args.host,
        args.port,
        open_timeout=args.open_timeout,
        allow_local_fallback=args.local_fallback,
    )
    if uri != primary_uri:
        printt("Using %s (local port forward / tunnel)", uri)
    try:
        await _run_stream_session(ws, args)
    finally:
        await ws.close()


async def _run_stream_session(ws, args):
    await ws.send(
        proto.encode_message(
            proto.MSG_HELLO, client="pc-cli", version=proto.PROTOCOL_VERSION
        )
    )
    start_params = {
        "pitch": args.pitch,
        "index_rate": args.index_rate,
        "f0method": args.f0method,
        "block_time": args.block_time,
        "crossfade_time": args.crossfade_time,
    }
    if args.pth:
        start_params["pth_path"] = args.pth
    if args.index:
        start_params["index_path"] = args.index
    await ws.send(proto.encode_message(proto.MSG_START, **start_params))

    audio_cfg = await _await_ready(ws)
    block_frame = audio_cfg["block_frame"]
    sample_rate = audio_cfg["sample_rate"]
    printt(
        "Ready: sample_rate=%d block_frame=%d (%.0f ms/block)",
        sample_rate,
        block_frame,
        1000.0 * block_frame / sample_rate,
    )

    in_idx = find_device(args.input, "input")
    out_idx = find_device(args.output, "output")
    out_channels = 2
    if out_idx is not None:
        out_channels = min(2, sd.query_devices(out_idx)["max_output_channels"]) or 1

    bridge = AudioBridge(block_frame, sample_rate, out_channels)
    loop = asyncio.get_event_loop()
    running = {"flag": True}

    with sd.InputStream(
        device=in_idx,
        channels=1,
        samplerate=sample_rate,
        blocksize=block_frame,
        dtype="float32",
        latency="low",
        callback=bridge.input_callback,
    ), sd.OutputStream(
        device=out_idx,
        channels=out_channels,
        samplerate=sample_rate,
        blocksize=block_frame,
        dtype="float32",
        latency="low",
        callback=bridge.output_callback,
    ):
        printt("Streaming. Press Ctrl+C to stop.")
        sender = asyncio.create_task(_sender(ws, bridge, loop, running))
        receiver = asyncio.create_task(_receiver(ws, bridge, block_frame, running))
        stats = asyncio.create_task(_stats_poller(ws, args.stats_interval, running))
        try:
            await asyncio.gather(sender, receiver, stats)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            running["flag"] = False
            for task in (sender, receiver, stats):
                task.cancel()


async def _await_ready(ws) -> dict:
    while True:
        message = await ws.recv()
        if isinstance(message, bytes):
            continue
        msg = proto.decode_message(message)
        if msg["type"] == proto.MSG_READY:
            return msg
        if msg["type"] == proto.MSG_CONFIG:
            continue
        if msg["type"] == proto.MSG_ERROR:
            raise RuntimeError(f"Server error: {msg.get('message')}")


def _get_block(send_queue):
    try:
        return send_queue.get(timeout=0.1)
    except queue.Empty:
        return None


async def _sender(ws, bridge: AudioBridge, loop, running):
    while running["flag"]:
        block = await loop.run_in_executor(None, _get_block, bridge.send_queue)
        if block is None:
            continue
        await ws.send(proto.encode_audio(block))


async def _receiver(ws, bridge: AudioBridge, block_frame: int, running):
    while running["flag"]:
        try:
            message = await ws.recv()
        except websockets.ConnectionClosed:
            printt("Connection closed by server.")
            running["flag"] = False
            break
        if isinstance(message, bytes):
            try:
                bridge.push_output(proto.decode_audio(message, block_frame))
            except ValueError as e:
                printt("Bad audio frame: %s", str(e))
        else:
            msg = proto.decode_message(message)
            if msg["type"] == proto.MSG_STATS:
                printt(
                    "infer_ms=%s dropped_blocks=%s",
                    msg.get("infer_ms"),
                    msg.get("dropped_blocks"),
                )
            elif msg["type"] == proto.MSG_ERROR:
                printt("Server error: %s", msg.get("message"))


async def _stats_poller(ws, interval: float, running):
    if interval <= 0:
        return
    while running["flag"]:
        await asyncio.sleep(interval)
        try:
            await ws.send(proto.encode_message(proto.MSG_STATS))
        except websockets.ConnectionClosed:
            break


def list_devices():
    print(sd.query_devices())


def parse_args():
    parser = argparse.ArgumentParser(description="RVC realtime streaming client")
    parser.add_argument("--host", required=False, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=proto.DEFAULT_PORT)
    parser.add_argument("--input", default="", help="Input device name substring")
    parser.add_argument(
        "--output",
        default="CABLE Input",
        help="Output device name substring (e.g. 'CABLE Input')",
    )
    parser.add_argument("--pitch", type=int, default=0)
    parser.add_argument("--index-rate", dest="index_rate", type=float, default=0.3)
    parser.add_argument("--f0method", default="rmvpe")
    parser.add_argument(
        "--block-time",
        dest="block_time",
        type=float,
        default=0.2,
        help="Audio block size in seconds (lower=less latency, 0.15-0.25 for calls)",
    )
    parser.add_argument(
        "--crossfade-time",
        dest="crossfade_time",
        type=float,
        default=0.06,
        help="Crossfade between blocks in seconds",
    )
    parser.add_argument("--pth", default="", help="Override server default .pth")
    parser.add_argument("--index", default="", help="Override server default .index")
    parser.add_argument(
        "--stats-interval",
        dest="stats_interval",
        type=float,
        default=3.0,
        help="Seconds between stats requests (0 to disable)",
    )
    parser.add_argument(
        "--list-devices", action="store_true", help="List audio devices and exit"
    )
    parser.add_argument(
        "--open-timeout",
        dest="open_timeout",
        type=float,
        default=10.0,
        help="WebSocket connect timeout in seconds",
    )
    parser.add_argument(
        "--local-fallback",
        dest="local_fallback",
        action="store_true",
        help="Retry 127.0.0.1 when the requested host is unreachable (dev tunnel)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.list_devices:
        list_devices()
        return
    try:
        asyncio.run(run_client(args))
    except ConnectionError as e:
        printt(str(e))
        sys.exit(1)
    except KeyboardInterrupt:
        printt("Stopped.")


if __name__ == "__main__":
    main()
