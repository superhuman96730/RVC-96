@echo off
REM GPU server — listen on all interfaces for remote clients (no Docker).
REM Edit model paths if needed. List models: python tools\rvc_stream_server.py --list-models
runtime\python.exe tools\rvc_stream_server.py --host 0.0.0.0 --port 6051 --profile telegram
pause
