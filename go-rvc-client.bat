@echo off
REM Edit --host to the GPU PC's LAN IP, and device names as needed.
REM List devices first with:  runtime\python.exe tools\rvc_stream_client.py --list-devices
runtime\python.exe tools\rvc_stream_client.py --host 192.168.0.10 --port 8765 --output "CABLE Input" --pitch 0 --index-rate 0.4
pause
