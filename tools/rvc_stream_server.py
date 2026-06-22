"""GPU PC RVC realtime streaming server.

Exposes the realtime voice-conversion pipeline (``RealtimeVCSession``) over a
WebSocket so a lightweight client PC can stream microphone audio in and play
the converted audio out. Designed for a single concurrent session on a
low-VRAM GPU such as the GTX 1060 (5GB).

Usage:
    python tools/rvc_stream_server.py --host 0.0.0.0 --port 8765 \
        --pth assets/weights/model.pth --index logs/model/added_xxx.index
"""

import argparse
import asyncio
import os
import sys
import threading
import traceback

now_dir = os.getcwd()
sys.path.append(now_dir)

from dotenv import load_dotenv

load_dotenv()

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from configs.config import Config
from tools import stream_protocol as proto
from tools.realtime_session import (
    RealtimeVCConfig,
    RealtimeVCSession,
    start_harvest_workers,
)


def printt(strr, *args):
    if len(args) == 0:
        print(strr)
    else:
        print(strr % args)


# GTX 1060 friendly defaults; overridable per-connection via the start message.
DEFAULTS = {
    "pitch": 0,
    "index_rate": 0.4,
    "block_time": 0.35,
    "crossfade_time": 0.08,
    "extra_time": 1.5,
    "f0method": "rmvpe",
    "threhold": -60,
    "rms_mix_rate": 0.0,
    "I_noise_reduce": False,
    "O_noise_reduce": False,
}

# Low-latency presets for Telegram / Android inject (see clients/docs/).
PROFILE_PRESETS = {
    "default": {},
    "telegram": {
        "block_time": 0.2,
        "crossfade_time": 0.06,
        "extra_time": 1.0,
        "index_rate": 0.4,
    },
}


class ServerState:
    """Process-wide singletons: torch config and harvest workers."""

    def __init__(self, args):
        self.args = args
        self.profile = args.profile
        self.config = Config()
        self.n_cpu = max(1, min(args.n_cpu, 8))
        self.inp_q, self.opt_q = start_harvest_workers(self.n_cpu)
        # Only one inference session at a time (single low-VRAM GPU).
        self.session_lock = threading.Lock()
        self.busy = False


class ClientSession:
    """Per-connection inference worker.

    A background thread runs ``process_block`` so the async receive loop never
    blocks. Only the most recent input block is processed; intermediate blocks
    are dropped (and counted) when inference falls behind realtime.
    """

    def __init__(self, state: ServerState, ws: WebSocket, loop):
        self.state = state
        self.ws = ws
        self.loop = loop
        self.session: RealtimeVCSession | None = None
        self._pending = None
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._dropped = 0
        self._thread: threading.Thread | None = None

    def build(self, params: dict):
        merged = dict(DEFAULTS)
        profile = params.pop("_profile", None)
        if profile and profile in PROFILE_PRESETS:
            merged.update(PROFILE_PRESETS[profile])
        merged.update(params)
        pth = merged.get("pth_path") or self.state.args.pth
        index = merged.get("index_path") or self.state.args.index
        if not pth or not os.path.exists(pth):
            raise FileNotFoundError(f"pth not found: {pth}")
        if not index or not os.path.exists(index):
            raise FileNotFoundError(f"index not found: {index}")
        vc_config = RealtimeVCConfig(
            pth_path=pth,
            index_path=index,
            pitch=int(merged["pitch"]),
            block_time=float(merged["block_time"]),
            threhold=int(merged["threhold"]),
            crossfade_time=float(merged["crossfade_time"]),
            extra_time=float(merged["extra_time"]),
            I_noise_reduce=bool(merged["I_noise_reduce"]),
            O_noise_reduce=bool(merged["O_noise_reduce"]),
            rms_mix_rate=float(merged["rms_mix_rate"]),
            index_rate=float(merged["index_rate"]),
            n_cpu=self.state.n_cpu,
            f0method=merged["f0method"],
        )
        self.session = RealtimeVCSession(
            self.state.config, vc_config, self.state.inp_q, self.state.opt_q
        )
        self.session.warm_up(2)
        self._running = True
        self._thread = threading.Thread(target=self._infer_loop, daemon=True)
        self._thread.start()

    def audio_config(self) -> dict:
        assert self.session is not None
        return {
            "sample_rate": int(self.session.vc_config.samplerate),
            "block_frame": int(self.session.block_frame),
            "bytes_per_block": int(self.session.bytes_per_block),
            "block_time": float(self.session.vc_config.block_time),
        }

    def submit(self, indata):
        with self._lock:
            if self._pending is not None:
                self._dropped += 1
            self._pending = indata
        self._event.set()

    def _infer_loop(self):
        while self._running:
            if not self._event.wait(timeout=0.1):
                continue
            self._event.clear()
            with self._lock:
                indata = self._pending
                self._pending = None
            if indata is None:
                continue
            try:
                out = self.session.process_block(indata)
            except Exception:
                printt(traceback.format_exc())
                continue
            data = proto.encode_audio(out)
            fut = asyncio.run_coroutine_threadsafe(
                self.ws.send_bytes(data), self.loop
            )
            try:
                fut.result(timeout=5.0)
            except Exception:
                # Client gone or slow; stop trying.
                self._running = False
                break

    def stats(self) -> dict:
        infer_ms = self.session.last_infer_ms if self.session else 0
        return {"infer_ms": infer_ms, "dropped_blocks": self._dropped}

    def close(self):
        self._running = False
        self._event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self.session is not None:
            self.session.close()
            self.session = None


def build_app(state: ServerState) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    async def health():
        return {"status": "ok", "busy": state.busy}

    @app.websocket("/stream")
    async def stream(ws: WebSocket):
        await ws.accept()
        loop = asyncio.get_event_loop()
        # Enforce a single concurrent session.
        acquired = state.session_lock.acquire(blocking=False)
        if not acquired:
            await ws.send_text(
                proto.encode_message(
                    proto.MSG_ERROR,
                    code="busy",
                    message="Server already serving another client.",
                )
            )
            await ws.close()
            return
        state.busy = True
        client = ClientSession(state, ws, loop)
        try:
            # Informational config (authoritative values follow in 'ready').
            await ws.send_text(
                proto.encode_message(
                    proto.MSG_CONFIG,
                    sample_rate=40000,
                    block_time=DEFAULTS["block_time"],
                    protocol_version=proto.PROTOCOL_VERSION,
                )
            )
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text") is not None:
                    await _handle_control(ws, client, message["text"])
                elif message.get("bytes") is not None:
                    if client.session is None:
                        await ws.send_text(
                            proto.encode_message(
                                proto.MSG_ERROR,
                                code="not_started",
                                message="Send 'start' before audio.",
                            )
                        )
                        continue
                    try:
                        indata = proto.decode_audio(
                            message["bytes"], client.session.block_frame
                        )
                    except ValueError as e:
                        await ws.send_text(
                            proto.encode_message(
                                proto.MSG_ERROR, code="bad_frame", message=str(e)
                            )
                        )
                        continue
                    client.submit(indata)
        except WebSocketDisconnect:
            pass
        except Exception:
            printt(traceback.format_exc())
        finally:
            client.close()
            state.busy = False
            state.session_lock.release()

    async def _handle_control(ws: WebSocket, client: ClientSession, text: str):
        try:
            msg = proto.decode_message(text)
        except ValueError as e:
            await ws.send_text(
                proto.encode_message(proto.MSG_ERROR, code="bad_json", message=str(e))
            )
            return
        mtype = msg["type"]
        if mtype == proto.MSG_HELLO:
            printt("Client hello: %s", msg.get("client", "unknown"))
        elif mtype == proto.MSG_START:
            try:
                params = proto.filter_start_params(msg)
                if state.profile and state.profile != "default":
                    params["_profile"] = state.profile
                client.build(params)
            except Exception as e:
                printt(traceback.format_exc())
                await ws.send_text(
                    proto.encode_message(
                        proto.MSG_ERROR, code="start_failed", message=str(e)
                    )
                )
                return
            cfg = client.audio_config()
            await ws.send_text(proto.encode_message(proto.MSG_CONFIG, **cfg))
            await ws.send_text(proto.encode_message(proto.MSG_READY, **cfg))
            printt("Session ready: %s", cfg)
        elif mtype == proto.MSG_STATS:
            await ws.send_text(proto.encode_message(proto.MSG_STATS, **client.stats()))
        elif mtype == proto.MSG_STOP:
            client.close()
            await ws.send_text(
                proto.encode_message(proto.MSG_STATS, **client.stats())
            )
        else:
            await ws.send_text(
                proto.encode_message(
                    proto.MSG_ERROR,
                    code="unknown_type",
                    message=f"Unknown message type: {mtype}",
                )
            )

    return app


def parse_args():
    parser = argparse.ArgumentParser(description="RVC realtime streaming server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address")
    parser.add_argument("--port", type=int, default=proto.DEFAULT_PORT)
    parser.add_argument("--pth", default="", help="Default .pth model path")
    parser.add_argument("--index", default="", help="Default .index path")
    parser.add_argument(
        "--n_cpu", type=int, default=4, help="Harvest worker processes (max 8)"
    )
    parser.add_argument(
        "--profile",
        choices=sorted(PROFILE_PRESETS.keys()),
        default="default",
        help="Server-side preset (telegram = low-latency for call apps)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    state = ServerState(args)
    app = build_app(state)
    printt(
        "RVC stream server on ws://%s:%d/stream (device=%s)",
        args.host,
        args.port,
        str(state.config.device),
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
