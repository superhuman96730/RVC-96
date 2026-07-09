@echo off
REM Client PC — set --host to the GPU server's public or LAN IP.
REM List devices: runtime\python.exe tools\rvc_stream_client.py --list-devices
REM Dev tunnel only: add --local-fallback
runtime\python.exe tools\rvc_stream_client.py --host 142.160.234.215 --port 6051 --output "CABLE Input" --block-time 0.2 --crossfade-time 0.06 --pitch 0 --index-rate 0.3 --stats-interval 3
pause
