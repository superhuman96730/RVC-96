"""Wire protocol shared by the RVC streaming server and clients.

Control messages are JSON text frames; audio is sent as raw little-endian
float32 mono binary frames of exactly ``block_frame`` samples. Keeping the
schema in one module lets the server, the PC client and any future client
(e.g. Android) stay in sync.
"""

import asyncio
import json
import socket
import urllib.error
import urllib.request

import numpy as np

PROTOCOL_VERSION = 1
DEFAULT_PORT = 24375

# Message types
MSG_HELLO = "hello"  # client -> server
MSG_CONFIG = "config"  # server -> client
MSG_START = "start"  # client -> server
MSG_READY = "ready"  # server -> client
MSG_ERROR = "error"  # server -> client
MSG_STATS = "stats"  # server -> client
MSG_STOP = "stop"  # client -> server

# Parameters a client may send in a ``start`` message. Anything omitted falls
# back to the server defaults (tuned for GTX 1060 in the server module).
START_PARAM_KEYS = (
    "pth_path",
    "index_path",
    "pitch",
    "index_rate",
    "block_time",
    "crossfade_time",
    "extra_time",
    "f0method",
    "threhold",
    "rms_mix_rate",
    "I_noise_reduce",
    "O_noise_reduce",
    "n_cpu",
)


def block_frame_for(samplerate: int, block_time: float) -> int:
    """Replicate gui_v1 / RealtimeVCSession block sizing.

    ``zc = samplerate // 100`` and the block is rounded to a multiple of zc.
    """
    zc = samplerate // 100
    return int(round(block_time * samplerate / zc)) * zc


def encode_message(msg_type: str, **fields) -> str:
    payload = {"type": msg_type}
    payload.update(fields)
    return json.dumps(payload)


def decode_message(text: str) -> dict:
    msg = json.loads(text)
    if not isinstance(msg, dict) or "type" not in msg:
        raise ValueError("Malformed control message: missing 'type'")
    return msg


def encode_audio(samples: np.ndarray) -> bytes:
    """Pack a mono float32 block into little-endian bytes."""
    arr = np.ascontiguousarray(samples, dtype="<f4")
    return arr.tobytes()


def decode_audio(data: bytes, expected_samples: int | None = None) -> np.ndarray:
    """Unpack a little-endian float32 block.

    Raises ``ValueError`` if ``expected_samples`` is given and does not match,
    so a desynced client/server is detected immediately rather than producing
    garbled audio.
    """
    if len(data) % 4 != 0:
        raise ValueError(f"Audio frame not float32-aligned: {len(data)} bytes")
    samples = np.frombuffer(data, dtype="<f4")
    if expected_samples is not None and samples.shape[0] != expected_samples:
        raise ValueError(
            f"Audio frame has {samples.shape[0]} samples, expected {expected_samples}"
        )
    return np.array(samples, dtype=np.float32)


def filter_start_params(msg: dict) -> dict:
    """Extract only known start parameters from a ``start`` message."""
    return {k: msg[k] for k in START_PARAM_KEYS if k in msg and msg[k] is not None}


def stream_uri(host: str, port: int) -> str:
    return f"ws://{host}:{port}/stream"


def is_loopback_host(host: str) -> bool:
    return host.strip().lower() in ("127.0.0.1", "localhost", "::1")


def probe_stream_server(host: str, port: int, timeout: float = 2.0) -> bool:
    """Return True when an RVC stream server answers on ``host:port``."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(
                (
                    "GET /health HTTP/1.1\r\n"
                    f"Host: {host}:{port}\r\n"
                    "Connection: close\r\n\r\n"
                ).encode()
            )
            sock.settimeout(timeout)
            data = sock.recv(512)
            return b'"status"' in data and b"ok" in data
    except OSError:
        return False


def _public_access_hint(host: str, port: int) -> str:
    return (
        f"Start the server with: python tools/rvc_stream_server.py "
        f"--host 0.0.0.0 --port {port}. "
        f"Allow inbound TCP {port} in the host firewall. "
        f"Test: curl http://127.0.0.1:{port}/health then "
        f"curl http://{host}:{port}/health from the client PC."
    )


def resolve_reachable_host(
    host: str,
    port: int,
    *,
    allow_local_fallback: bool = False,
    timeout: float = 5.0,
) -> tuple[str, bool]:
    """Return ``(host, used_local_fallback)`` for a server that answers ``/health``."""
    host = host.strip()
    if probe_stream_server(host, port, timeout=timeout):
        return host, False
    if allow_local_fallback and not is_loopback_host(host):
        if probe_stream_server("127.0.0.1", port, timeout=min(3.0, timeout)):
            return "127.0.0.1", True
    raise ConnectionError(
        f"RVC stream server not reachable at {host}:{port}. "
        f"{_public_access_hint(host, port)}"
    )


def fetch_models_http(
    host: str,
    port: int,
    *,
    timeout: float = 8.0,
    allow_local_fallback: bool = False,
) -> tuple[list[dict], str]:
    """``GET /models``; returns ``(models, host_used)``."""
    resolved, _via_fallback = resolve_reachable_host(
        host,
        port,
        allow_local_fallback=allow_local_fallback,
        timeout=min(5.0, timeout),
    )
    url = f"http://{resolved}:{port}/models"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except urllib.error.URLError as exc:
        raise ConnectionError(
            f"GET /models failed at {url}: {exc}. {_public_access_hint(host, port)}"
        ) from exc
    models = data.get("models", [])
    if not isinstance(models, list):
        raise ValueError("Invalid /models response: missing 'models' list")
    return models, resolved


async def connect_stream(
    host: str,
    port: int,
    *,
    open_timeout: float = 10.0,
    allow_local_fallback: bool = False,
    max_size=None,
):
    """Open a WebSocket to the RVC stream server.

  Returns ``(websocket, uri_used)``. Caller must ``await websocket.close()``.
    """
    import websockets

    resolved, via_fallback = resolve_reachable_host(
        host,
        port,
        allow_local_fallback=allow_local_fallback,
        timeout=min(5.0, open_timeout),
    )
    uri = stream_uri(resolved, port)
    try:
        ws = await websockets.connect(
            uri, max_size=max_size, open_timeout=open_timeout
        )
        return ws, uri
    except (asyncio.TimeoutError, ConnectionRefusedError, OSError) as exc:
        hint = _public_access_hint(host, port)
        if via_fallback:
            hint = (
                f"Health check used 127.0.0.1 tunnel fallback, "
                f"but WebSocket to {uri} failed. {hint}"
            )
        raise ConnectionError(
            f"WebSocket connect failed for {uri} ({type(exc).__name__}). {hint}"
        ) from exc
