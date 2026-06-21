"""RVC realtime streaming client (PySimpleGUI).

A thin GUI over the CLI client core: pick server IP/port, pitch, index rate,
and input/output devices, then connect. The network/audio loop runs in a
background thread; live infer time and dropped-block stats are shown in the
window. Intended for the lightweight client PC (no GPU needed).
"""

import asyncio
import os
import sys
import threading

now_dir = os.getcwd()
sys.path.append(now_dir)

import PySimpleGUI as sg
import sounddevice as sd
import websockets

from tools import stream_protocol as proto
from tools.rvc_stream_client import AudioBridge, find_device


def list_io_devices():
    devices = sd.query_devices()
    inputs = [d["name"] for d in devices if d["max_input_channels"] > 0]
    outputs = [d["name"] for d in devices if d["max_output_channels"] > 0]
    return inputs, outputs


class StreamClientGUI:
    def __init__(self):
        self.window = None
        self.thread = None
        self.stop_event = threading.Event()
        self.launch()

    def launch(self):
        sg.theme("LightBlue3")
        inputs, outputs = list_io_devices()
        default_out = next((o for o in outputs if "CABLE Input" in o), outputs[0] if outputs else "")
        layout = [
            [
                sg.Frame(
                    "Server",
                    [
                        [sg.Text("Host"), sg.Input("192.168.0.10", key="host", size=(18, 1)),
                         sg.Text("Port"), sg.Input(str(proto.DEFAULT_PORT), key="port", size=(8, 1))],
                    ],
                )
            ],
            [
                sg.Frame(
                    "Audio devices",
                    [
                        [sg.Text("Input"), sg.Combo(inputs, default_value=inputs[0] if inputs else "", key="input", size=(40, 1))],
                        [sg.Text("Output"), sg.Combo(outputs, default_value=default_out, key="output", size=(40, 1))],
                        [sg.Button("Reload devices", key="reload")],
                    ],
                )
            ],
            [
                sg.Frame(
                    "Conversion",
                    [
                        [sg.Text("Pitch"), sg.Slider((-24, 24), 0, resolution=1, orientation="h", key="pitch", size=(30, 15))],
                        [sg.Text("Index rate"), sg.Slider((0.0, 1.0), 0.4, resolution=0.01, orientation="h", key="index_rate", size=(30, 15))],
                        [sg.Text("F0 method"),
                         sg.Combo(["rmvpe", "pm", "harvest", "crepe"], default_value="rmvpe", key="f0method", size=(10, 1))],
                    ],
                )
            ],
            [
                sg.Button("Connect", key="connect"),
                sg.Button("Disconnect", key="disconnect", disabled=True),
                sg.Text("Status:"), sg.Text("idle", key="status", size=(20, 1)),
            ],
            [
                sg.Text("infer_ms:"), sg.Text("0", key="infer_ms", size=(8, 1)),
                sg.Text("dropped:"), sg.Text("0", key="dropped", size=(8, 1)),
            ],
        ]
        self.window = sg.Window("RVC Stream Client", layout, finalize=True)
        self.event_loop()

    def event_loop(self):
        while True:
            event, values = self.window.read()
            if event == sg.WINDOW_CLOSED:
                self.stop_event.set()
                break
            if event == "reload":
                inputs, outputs = list_io_devices()
                self.window["input"].update(values=inputs)
                self.window["output"].update(values=outputs)
            elif event == "connect":
                self.start(values)
            elif event == "disconnect":
                self.stop()
            elif event == "stats":
                self.window["infer_ms"].update(values["stats"][0])
                self.window["dropped"].update(values["stats"][1])
            elif event == "status":
                self.window["status"].update(values["status"])
            elif event == "stopped":
                self.window["connect"].update(disabled=False)
                self.window["disconnect"].update(disabled=True)
                self.window["status"].update("idle")
        self.window.close()

    def start(self, values):
        if self.thread is not None and self.thread.is_alive():
            return
        self.stop_event.clear()
        params = {
            "host": values["host"].strip(),
            "port": int(values["port"]),
            "input": values["input"],
            "output": values["output"],
            "pitch": int(values["pitch"]),
            "index_rate": float(values["index_rate"]),
            "f0method": values["f0method"],
        }
        self.window["connect"].update(disabled=True)
        self.window["disconnect"].update(disabled=False)
        self.window["status"].update("connecting")
        self.thread = threading.Thread(target=self._run, args=(params,), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _run(self, params):
        try:
            asyncio.run(self._client(params))
        except Exception as e:
            self.window.write_event_value("status", f"error: {e}")
        finally:
            self.window.write_event_value("stopped", True)

    async def _client(self, params):
        uri = f"ws://{params['host']}:{params['port']}/stream"
        async with websockets.connect(uri, max_size=None) as ws:
            await ws.send(proto.encode_message(proto.MSG_HELLO, client="pc-gui", version=proto.PROTOCOL_VERSION))
            await ws.send(
                proto.encode_message(
                    proto.MSG_START,
                    pitch=params["pitch"],
                    index_rate=params["index_rate"],
                    f0method=params["f0method"],
                )
            )
            audio_cfg = await self._await_ready(ws)
            block_frame = audio_cfg["block_frame"]
            sample_rate = audio_cfg["sample_rate"]
            self.window.write_event_value("status", "streaming")

            in_idx = find_device(params["input"], "input")
            out_idx = find_device(params["output"], "output")
            out_channels = 2
            if out_idx is not None:
                out_channels = min(2, sd.query_devices(out_idx)["max_output_channels"]) or 1
            bridge = AudioBridge(block_frame, sample_rate, out_channels)
            loop = asyncio.get_event_loop()

            with sd.InputStream(
                device=in_idx, channels=1, samplerate=sample_rate,
                blocksize=block_frame, dtype="float32", latency="high",
                callback=bridge.input_callback,
            ), sd.OutputStream(
                device=out_idx, channels=out_channels, samplerate=sample_rate,
                blocksize=block_frame, dtype="float32", latency="high",
                callback=bridge.output_callback,
            ):
                sender = asyncio.create_task(self._sender(ws, bridge, loop))
                receiver = asyncio.create_task(self._receiver(ws, bridge, block_frame))
                stats = asyncio.create_task(self._stats(ws))
                while not self.stop_event.is_set():
                    if sender.done() or receiver.done():
                        break
                    await asyncio.sleep(0.1)
                for task in (sender, receiver, stats):
                    task.cancel()

    async def _await_ready(self, ws):
        while True:
            message = await ws.recv()
            if isinstance(message, bytes):
                continue
            msg = proto.decode_message(message)
            if msg["type"] == proto.MSG_READY:
                return msg
            if msg["type"] == proto.MSG_ERROR:
                raise RuntimeError(msg.get("message"))

    async def _sender(self, ws, bridge, loop):
        import queue

        def get_block():
            try:
                return bridge.send_queue.get(timeout=0.1)
            except queue.Empty:
                return None

        while not self.stop_event.is_set():
            block = await loop.run_in_executor(None, get_block)
            if block is None:
                continue
            await ws.send(proto.encode_audio(block))

    async def _receiver(self, ws, bridge, block_frame):
        while not self.stop_event.is_set():
            try:
                message = await ws.recv()
            except websockets.ConnectionClosed:
                break
            if isinstance(message, bytes):
                try:
                    bridge.push_output(proto.decode_audio(message, block_frame))
                except ValueError:
                    pass
            else:
                msg = proto.decode_message(message)
                if msg["type"] == proto.MSG_STATS:
                    self.window.write_event_value(
                        "stats", (msg.get("infer_ms"), msg.get("dropped_blocks"))
                    )

    async def _stats(self, ws):
        while not self.stop_event.is_set():
            await asyncio.sleep(3.0)
            try:
                await ws.send(proto.encode_message(proto.MSG_STATS))
            except websockets.ConnectionClosed:
                break


if __name__ == "__main__":
    StreamClientGUI()
