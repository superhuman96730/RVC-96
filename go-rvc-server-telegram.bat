@echo off
REM RVC server with low-latency telegram/android inject profile
runtime\python.exe tools\rvc_stream_server.py --host 0.0.0.0 --port 6051 --profile telegram --pth assets\weights\mi-test-kji.pth --index logs\mi-test-kji\added_IVF352_Flat_nprobe_1_mi-test-kji_v2.index
pause
