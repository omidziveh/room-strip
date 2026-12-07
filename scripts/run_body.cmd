@echo off
rem Hermes body — the strip shows agent state while Hermes is fullscreen.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python hermes_body.py>> "..\logs\body.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
