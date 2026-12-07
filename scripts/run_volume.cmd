@echo off
rem Volume shower — the strip is a volume bar while the master volume moves.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python volume.py>> "..\logs\volume.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
