#!/system/bin/sh
# Research PoC — snd-aloop is rarely available on retail Android kernels.
modprobe snd-aloop 2>/dev/null
exit 0
