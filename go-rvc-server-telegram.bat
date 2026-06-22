@echo off
REM RVC server with low-latency telegram/android inject profile
runtime\python.exe tools\rvc_stream_server.py --host 0.0.0.0 --port 8765 --profile telegram
pause
