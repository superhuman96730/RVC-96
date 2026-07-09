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


def _patch_torch_load_for_fairseq():
    """PyTorch 2.6+ defaults weights_only=True; fairseq Hubert checkpoints need False."""
    try:
        import torch
    except ImportError:
        return
    if getattr(torch.load, "_rvc_stream_patched", False):
        return
    _orig_load = torch.load

    def _load(*args, **kwargs):
        kwargs.setdefault("weights_only", False)
        return _orig_load(*args, **kwargs)

    _load._rvc_stream_patched = True
    torch.load = _load


# Realtime defaults (overridable per-connection via the start message).
# Telegram/call profile values are used as the global default for lower latency.
DEFAULTS = {
    "pitch": 0,
    "index_rate": 0.3,
    "block_time": 0.2,
    "crossfade_time": 0.06,
    "extra_time": 1.0,
    "f0method": "rmvpe",
    "threhold": -60,
    "rms_mix_rate": 0.0,
    "I_noise_reduce": False,
    "O_noise_reduce": False,
}

# Low-latency presets for Telegram / Android inject (see clients/docs/).
PROFILE_PRESETS = {
    "default": {
        "block_time": 0.35,
        "crossfade_time": 0.08,
        "extra_time": 1.5,
        "index_rate": 0.4,
    },
    "telegram": {
        "block_time": 0.2,
        "crossfade_time": 0.06,
        "extra_time": 1.0,
        "index_rate": 0.3,
    },
}


def discover_model_pairs(root_dir: str | None = None) -> list[tuple[str, str, str]]:
    """Return (model_name, pth_path, index_path) for each trained voice."""
    root = root_dir or now_dir
    weights_dir = os.path.join(root, "assets", "weights")
    logs_dir = os.path.join(root, "logs")
    pairs: list[tuple[str, str, str]] = []
    if not os.path.isdir(weights_dir):
        return pairs
    for fname in sorted(os.listdir(weights_dir)):
        if not fname.endswith(".pth"):
            continue
        stem = fname[:-4]
        pth = os.path.join(weights_dir, fname)
        log_sub = os.path.join(logs_dir, stem)
        if not os.path.isdir(log_sub):
            continue
        index = None
        for idx_name in sorted(os.listdir(log_sub)):
            if idx_name.endswith(".index") and idx_name.startswith("added_"):
                index = os.path.join(log_sub, idx_name)
                break
        if index is None:
            for idx_name in sorted(os.listdir(log_sub)):
                if idx_name.endswith(".index"):
                    index = os.path.join(log_sub, idx_name)
                    break
        if index and os.path.isfile(index):
            pairs.append((stem, pth, index))
    return pairs


def format_model_list_hint(root_dir: str | None = None) -> str:
    pairs = discover_model_pairs(root_dir)
    if not pairs:
        return (
            "No voice models found. Train a model or place files under "
            "assets/weights/*.pth and logs/<name>/*.index, then start the server with "
            "--pth and --index."
        )
    lines = ["Available models (use --pth and --index, or set RVC_DEFAULT_MODEL):"]
    for name, pth, index in pairs:
        lines.append(f"  {name}")
        lines.append(f"    --pth {pth} --index {index}")
    return "\n".join(lines)


def resolve_default_models(args) -> None:
    """Fill args.pth / args.index when omitted."""
    if args.pth and args.index:
        return
    pairs = discover_model_pairs()
    if not pairs:
        return
    by_name = {name: (pth, index) for name, pth, index in pairs}
    if args.pth and not args.index:
        stem = os.path.splitext(os.path.basename(args.pth))[0]
        if stem in by_name:
            _, args.index = by_name[stem]
        return
    if args.index and not args.pth:
        for name, pth, index in pairs:
            if os.path.abspath(index) == os.path.abspath(args.index):
                args.pth = pth
                return
    preferred = os.environ.get("RVC_DEFAULT_MODEL", "").strip()
    if preferred and preferred in by_name:
        args.pth, args.index = by_name[preferred]
        printt("Using model from RVC_DEFAULT_MODEL: %s", preferred)
        return
    pairs_by_mtime = sorted(pairs, key=lambda row: os.path.getmtime(row[1]), reverse=True)
    name, pth, index = pairs_by_mtime[0]
    args.pth, args.index = pth, index
    printt("Using newest model: %s", name)
    printt("  pth  : %s", pth)
    printt("  index: %s", index)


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
            raise FileNotFoundError(
                f"pth not found: {pth!r}\n{format_model_list_hint()}"
            )
        if not index or not os.path.exists(index):
            raise FileNotFoundError(
                f"index not found: {index!r}\n{format_model_list_hint()}"
            )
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

    @app.get("/models")
    async def list_models():
        pairs = discover_model_pairs()
        return {
            "models": [
                {"name": name, "pth_path": pth, "index_path": index}
                for name, pth, index in pairs
            ]
        }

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


# Flags understood by configs.config.Config.arg_parse()
_CONFIG_ARGV_FLAGS = frozenset(
    {"--port", "--pycmd", "--colab", "--noparallel", "--noautoopen", "--dml"}
)
_CONFIG_ARGV_WITH_VALUE = frozenset({"--port", "--pycmd"})


def _argv_for_config() -> list[str]:
    """Keep only flags Config() understands; drop stream-server-only flags."""
    out = [sys.argv[0]]
    i = 1
    while i < len(sys.argv):
        arg = sys.argv[i]
        if arg in _CONFIG_ARGV_FLAGS:
            out.append(arg)
            if arg in _CONFIG_ARGV_WITH_VALUE and i + 1 < len(sys.argv):
                i += 1
                out.append(sys.argv[i])
        elif any(arg.startswith(f"{f}=") for f in _CONFIG_ARGV_WITH_VALUE):
            out.append(arg)
        i += 1
    return out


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
        default="telegram",
        help="Server-side preset (telegram=low-latency calls, default=higher quality)",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="List discovered voice models and exit",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    _patch_torch_load_for_fairseq()
    if args.list_models:
        print(format_model_list_hint())
        return
    resolve_default_models(args)
    if not args.pth or not args.index:
        printt("ERROR: no default voice model. %s", format_model_list_hint())
        raise SystemExit(1)
    saved_argv = sys.argv
    sys.argv = _argv_for_config()
    try:
        state = ServerState(args)
        app = build_app(state)
    finally:
        sys.argv = saved_argv
    printt(
        "RVC stream server on ws://%s:%d/stream (device=%s)",
        args.host,
        args.port,
        str(state.config.device),
    )
    printt("HTTP health: http://<server-ip>:%d/health", args.port)
    printt("HTTP models: http://<server-ip>:%d/models", args.port)
    if args.host == "0.0.0.0":
        printt(
            "Remote clients: python tools/rvc_stream_client.py "
            "--host <this-machine-public-ip> --port %d",
            args.port,
        )
        printt(
            "Allow inbound TCP %d in the host firewall / security group.",
            args.port,
        )
    if args.host in ("127.0.0.1", "localhost", "::1"):
        printt(
            "WARNING: --host %s accepts local connections only. "
            "Use --host 0.0.0.0 for remote clients.",
            args.host,
        )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
