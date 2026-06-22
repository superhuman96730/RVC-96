"""Verify VB-Audio Virtual Cable is available for Telegram Desktop routing.

Usage:
    python tools/verify_vbcable.py
"""

import sys

try:
    import sounddevice as sd
except ImportError:
    print("ERROR: sounddevice not installed")
    sys.exit(1)


def main():
    devices = sd.query_devices()
    cable_in = []
    cable_out = []
    for idx, dev in enumerate(devices):
        name = dev["name"].lower()
        if "cable" in name:
            if dev["max_output_channels"] > 0:
                cable_in.append((idx, dev["name"]))
            if dev["max_input_channels"] > 0:
                cable_out.append((idx, dev["name"]))

    ok = bool(cable_in and cable_out)
    print("VB-Cable check for Telegram Desktop mic injection")
    print("-" * 50)
    if cable_in:
        print("Output targets (client --output):")
        for idx, name in cable_in:
            print(f"  [{idx}] {name}")
    else:
        print("MISSING: No CABLE Input output device (install VB-Audio Virtual Cable)")

    if cable_out:
        print("Telegram mic source (set in Telegram / Windows Recording):")
        for idx, name in cable_out:
            print(f"  [{idx}] {name}")
    else:
        print("MISSING: No CABLE Output input device")

    if ok:
        print("\nOK: VB-Cable devices found. See clients/docs/pc-vbcable-telegram.md")
        sys.exit(0)
    print("\nFAIL: Install VB-Cable from https://vb-audio.com/Cable/")
    sys.exit(1)


if __name__ == "__main__":
    main()
