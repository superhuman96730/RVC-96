"""Wire protocol shared by the RVC streaming server and clients.

Control messages are JSON text frames; audio is sent as raw little-endian
float32 mono binary frames of exactly ``block_frame`` samples. Keeping the
schema in one module lets the server, the PC client and any future client
(e.g. Android) stay in sync.
"""

import json

import numpy as np

PROTOCOL_VERSION = 1
DEFAULT_PORT = 8765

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
