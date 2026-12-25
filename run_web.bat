@echo off
rem Starts the web app: http://localhost:8000/call and http://localhost:8000/console. Keep this window open.
cd /d "%~dp0"
"C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" -m uvicorn web.server:app --host 0.0.0.0 --port 8000
pause
