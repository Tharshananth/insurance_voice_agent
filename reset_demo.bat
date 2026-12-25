@echo off
rem Clean slate before recording: old calls and test data move to logs\archive (nothing is deleted).
cd /d "%~dp0"
"C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" tools\demo_reset.py
pause
