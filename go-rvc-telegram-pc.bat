@echo off
REM Telegram Desktop mic injection via VB-Cable (no root).
REM 1) GPU PC: go-rvc-server.bat
REM 2) Edit --host to GPU PC IP
REM 3) Telegram mic = "CABLE Output (VB-Audio Virtual Cable)"
REM See clients/docs/pc-vbcable-telegram.md
runtime\python.exe tools\rvc_stream_client.py --host 192.168.0.10 --port 8081 --output "CABLE Input" --block-time 0.2 --crossfade-time 0.06 --pitch 0 --index-rate 0.3 --stats-interval 3
pause
