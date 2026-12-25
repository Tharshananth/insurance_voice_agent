@echo off
rem Starts the voice agent (joins every call started from the web page). Keep this window open.
cd /d "%~dp0"
"C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" agent.py dev
pause
