"""Reusable realtime voice-conversion session.

This module factors the realtime inference pipeline out of ``gui_v1.py`` so it
can be shared by the local GUI, the streaming server and any test harness.
It deliberately has no dependency on PySimpleGUI or sounddevice; callers feed
raw audio blocks in and receive converted blocks back.
"""

import multiprocessing
import sys
import threading
import time
import traceback
from dataclasses import dataclass

import librosa
import numpy as np
import torch
import torch.nn.functional as F
import torchaudio.transforms as tat

import tools.rvc_for_realtime as rvc_for_realtime
from configs.config import Config
from tools.torchgate import TorchGate


def printt(strr, *args):
    if len(args) == 0:
        print(strr)
    else:
        print(strr % args)


class Harvest(multiprocessing.Process):
    """Background worker for the multiprocess ``harvest`` F0 method.

    Identical to the worker historically defined in ``gui_v1.py``; kept here so
    both the GUI and the streaming server spawn the same implementation.
    """

    def __init__(self, inp_q, opt_q):
        multiprocessing.Process.__init__(self)
        self.inp_q = inp_q
        self.opt_q = opt_q

    def run(self):
        import numpy as np
        import pyworld

        while 1:
            idx, x, res_f0, n_cpu, ts = self.inp_q.get()
            f0, t = pyworld.harvest(
                x.astype(np.double),
                fs=16000,
                f0_ceil=1100,
                f0_floor=50,
                frame_period=10,
            )
            res_f0[idx] = f0
            if len(res_f0.keys()) >= n_cpu:
                self.opt_q.put(ts)


@dataclass
class RealtimeVCConfig:
    """Mirror of the legacy ``GUIConfig`` realtime fields."""

    pth_path: str = ""
    index_path: str = ""
    pitch: int = 0
    samplerate: int = 40000
    block_time: float = 0.35  # s
    threhold: int = -60
    crossfade_time: float = 0.08
    extra_time: float = 1.5
    I_noise_reduce: bool = False
    O_noise_reduce: bool = False
    rms_mix_rate: float = 0.0
    index_rate: float = 0.4
    n_cpu: int = 4
    f0method: str = "rmvpe"


class RealtimeVCSession:
    """Owns one RVC model instance plus the ring buffers / SOLA state for a
    single realtime stream. One session corresponds to one caller (GUI window,
    or one connected streaming client).
    """

    def __init__(
        self,
        config: Config,
        vc_config: RealtimeVCConfig,
        inp_q,
        opt_q,
        last_rvc=None,
    ) -> None:
        self.config = config
        self.vc_config = vc_config
        self.inp_q = inp_q
        self.opt_q = opt_q
        # "vc" performs conversion, "im" passes the input through (monitoring).
        self.function = "vc"
        self.last_infer_ms = 0
        self._lock = threading.Lock()
        self._setup(last_rvc)

    def _setup(self, last_rvc):
        torch.cuda.empty_cache()
        self.rvc = rvc_for_realtime.RVC(
            self.vc_config.pitch,
            self.vc_config.pth_path,
            self.vc_config.index_path,
            self.vc_config.index_rate,
            self.vc_config.n_cpu,
            self.inp_q,
            self.opt_q,
            self.config,
            last_rvc,
        )
        self.vc_config.samplerate = self.rvc.tgt_sr
        self.zc = self.rvc.tgt_sr // 100
        self.block_frame = (
            int(
                np.round(
                    self.vc_config.block_time
                    * self.vc_config.samplerate
                    / self.zc
                )
            )
            * self.zc
        )
        self.block_frame_16k = 160 * self.block_frame // self.zc
        self.crossfade_frame = (
            int(
                np.round(
                    self.vc_config.crossfade_time
                    * self.vc_config.samplerate
                    / self.zc
                )
            )
            * self.zc
        )
        self.sola_search_frame = self.zc
        self.extra_frame = (
            int(
                np.round(
                    self.vc_config.extra_time
                    * self.vc_config.samplerate
                    / self.zc
                )
            )
            * self.zc
        )
        self.input_wav: torch.Tensor = torch.zeros(
            self.extra_frame
            + self.crossfade_frame
            + self.sola_search_frame
            + self.block_frame,
            device=self.config.device,
            dtype=torch.float32,
        )
        self.input_wav_res: torch.Tensor = torch.zeros(
            160 * self.input_wav.shape[0] // self.zc,
            device=self.config.device,
            dtype=torch.float32,
        )
        self.pitch: np.ndarray = np.zeros(
            self.input_wav.shape[0] // self.zc,
            dtype="int32",
        )
        self.pitchf: np.ndarray = np.zeros(
            self.input_wav.shape[0] // self.zc,
            dtype="float64",
        )
        self.sola_buffer: torch.Tensor = torch.zeros(
            self.crossfade_frame, device=self.config.device, dtype=torch.float32
        )
        self.nr_buffer: torch.Tensor = self.sola_buffer.clone()
        self.output_buffer: torch.Tensor = self.input_wav.clone()
        self.res_buffer: torch.Tensor = torch.zeros(
            2 * self.zc, device=self.config.device, dtype=torch.float32
        )
        self.valid_rate = 1 - (self.extra_frame - 1) / self.input_wav.shape[0]
        self.fade_in_window: torch.Tensor = (
            torch.sin(
                0.5
                * np.pi
                * torch.linspace(
                    0.0,
                    1.0,
                    steps=self.crossfade_frame,
                    device=self.config.device,
                    dtype=torch.float32,
                )
            )
            ** 2
        )
        self.fade_out_window: torch.Tensor = 1 - self.fade_in_window
        self.resampler = tat.Resample(
            orig_freq=self.vc_config.samplerate,
            new_freq=16000,
            dtype=torch.float32,
        ).to(self.config.device)
        self.tg = TorchGate(
            sr=self.vc_config.samplerate, n_fft=4 * self.zc, prop_decrease=0.9
        ).to(self.config.device)

    @property
    def bytes_per_block(self) -> int:
        return self.block_frame * 4

    def change_key(self, new_key):
        self.rvc.change_key(new_key)

    def change_index_rate(self, new_index_rate):
        self.vc_config.index_rate = new_index_rate
        self.rvc.change_index_rate(new_index_rate)

    def process_block(self, indata: np.ndarray) -> np.ndarray:
        """Convert one block of mono float32 audio.

        ``indata`` must contain exactly ``block_frame`` samples at the model
        sample rate. Returns ``block_frame`` converted mono float32 samples.
        """
        with self._lock:
            return self._process_block(indata)

    def _process_block(self, indata: np.ndarray) -> np.ndarray:
        start_time = time.perf_counter()
        indata = np.ascontiguousarray(indata, dtype=np.float32)
        if self.vc_config.threhold > -60:
            rms = librosa.feature.rms(
                y=indata, frame_length=4 * self.zc, hop_length=self.zc
            )
            db_threhold = (
                librosa.amplitude_to_db(rms, ref=1.0)[0] < self.vc_config.threhold
            )
            for i in range(db_threhold.shape[0]):
                if db_threhold[i]:
                    indata[i * self.zc : (i + 1) * self.zc] = 0
        self.input_wav[: -self.block_frame] = self.input_wav[
            self.block_frame :
        ].clone()
        self.input_wav[-self.block_frame :] = torch.from_numpy(indata).to(
            self.config.device
        )
        self.input_wav_res[: -self.block_frame_16k] = self.input_wav_res[
            self.block_frame_16k :
        ].clone()
        if self.vc_config.I_noise_reduce and self.function == "vc":
            input_wav = self.input_wav[
                -self.crossfade_frame - self.block_frame - 2 * self.zc :
            ]
            input_wav = self.tg(
                input_wav.unsqueeze(0), self.input_wav.unsqueeze(0)
            )[0, 2 * self.zc :]
            input_wav[: self.crossfade_frame] *= self.fade_in_window
            input_wav[: self.crossfade_frame] += (
                self.nr_buffer * self.fade_out_window
            )
            self.nr_buffer[:] = input_wav[-self.crossfade_frame :]
            input_wav = torch.cat(
                (self.res_buffer[:], input_wav[: self.block_frame])
            )
            self.res_buffer[:] = input_wav[-2 * self.zc :]
            self.input_wav_res[-self.block_frame_16k - 160 :] = self.resampler(
                input_wav
            )[160:]
        else:
            self.input_wav_res[-self.block_frame_16k - 160 :] = self.resampler(
                self.input_wav[-self.block_frame - 2 * self.zc :]
            )[160:]
        if self.function == "vc":
            f0_extractor_frame = self.block_frame_16k + 800
            if self.vc_config.f0method == "rmvpe":
                f0_extractor_frame = (
                    5120 * ((f0_extractor_frame - 1) // 5120 + 1) - 160
                )
            infer_wav = self.rvc.infer(
                self.input_wav_res,
                self.input_wav_res[-f0_extractor_frame:].cpu().numpy(),
                self.block_frame_16k,
                self.valid_rate,
                self.pitch,
                self.pitchf,
                self.vc_config.f0method,
            )
            infer_wav = infer_wav[
                -self.crossfade_frame - self.sola_search_frame - self.block_frame :
            ]
        else:
            infer_wav = self.input_wav[
                -self.crossfade_frame - self.sola_search_frame - self.block_frame :
            ].clone()
        if (self.vc_config.O_noise_reduce and self.function == "vc") or (
            self.vc_config.I_noise_reduce and self.function == "im"
        ):
            self.output_buffer[: -self.block_frame] = self.output_buffer[
                self.block_frame :
            ].clone()
            self.output_buffer[-self.block_frame :] = infer_wav[-self.block_frame :]
            infer_wav = self.tg(
                infer_wav.unsqueeze(0), self.output_buffer.unsqueeze(0)
            ).squeeze(0)
        if self.vc_config.rms_mix_rate < 1 and self.function == "vc":
            rms1 = librosa.feature.rms(
                y=self.input_wav_res[-160 * infer_wav.shape[0] // self.zc :]
                .cpu()
                .numpy(),
                frame_length=640,
                hop_length=160,
            )
            rms1 = torch.from_numpy(rms1).to(self.config.device)
            rms1 = F.interpolate(
                rms1.unsqueeze(0),
                size=infer_wav.shape[0] + 1,
                mode="linear",
                align_corners=True,
            )[0, 0, :-1]
            rms2 = librosa.feature.rms(
                y=infer_wav[:].cpu().numpy(),
                frame_length=4 * self.zc,
                hop_length=self.zc,
            )
            rms2 = torch.from_numpy(rms2).to(self.config.device)
            rms2 = F.interpolate(
                rms2.unsqueeze(0),
                size=infer_wav.shape[0] + 1,
                mode="linear",
                align_corners=True,
            )[0, 0, :-1]
            rms2 = torch.max(rms2, torch.zeros_like(rms2) + 1e-3)
            infer_wav *= torch.pow(
                rms1 / rms2, torch.tensor(1 - self.vc_config.rms_mix_rate)
            )
        # SOLA algorithm from https://github.com/yxlllc/DDSP-SVC
        conv_input = infer_wav[
            None, None, : self.crossfade_frame + self.sola_search_frame
        ]
        cor_nom = F.conv1d(conv_input, self.sola_buffer[None, None, :])
        cor_den = torch.sqrt(
            F.conv1d(
                conv_input**2,
                torch.ones(1, 1, self.crossfade_frame, device=self.config.device),
            )
            + 1e-8
        )
        if sys.platform == "darwin":
            _, sola_offset = torch.max(cor_nom[0, 0] / cor_den[0, 0])
            sola_offset = sola_offset.item()
        else:
            sola_offset = torch.argmax(cor_nom[0, 0] / cor_den[0, 0])
        infer_wav = infer_wav[
            sola_offset : sola_offset + self.block_frame + self.crossfade_frame
        ]
        infer_wav[: self.crossfade_frame] *= self.fade_in_window
        infer_wav[: self.crossfade_frame] += self.sola_buffer * self.fade_out_window
        self.sola_buffer[:] = infer_wav[-self.crossfade_frame :]
        self.last_infer_ms = int((time.perf_counter() - start_time) * 1000)
        return infer_wav[: -self.crossfade_frame].cpu().numpy()

    def warm_up(self, blocks: int = 2):
        """Run a couple of silent blocks so pitch caches and lazy models
        (e.g. RMVPE) are initialised before the first real audio arrives."""
        silent = np.zeros(self.block_frame, dtype=np.float32)
        for _ in range(blocks):
            try:
                self.process_block(silent.copy())
            except Exception:
                printt(traceback.format_exc())

    def close(self):
        try:
            del self.rvc
        except Exception:
            pass
        torch.cuda.empty_cache()


def start_harvest_workers(n_cpu: int):
    """Spawn ``n_cpu`` harvest workers and return ``(inp_q, opt_q)``."""
    inp_q = multiprocessing.Queue()
    opt_q = multiprocessing.Queue()
    for _ in range(n_cpu):
        Harvest(inp_q, opt_q).start()
    return inp_q, opt_q
