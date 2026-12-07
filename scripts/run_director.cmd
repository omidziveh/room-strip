@echo off
rem The director — the only process that talks to the strip.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python director.py--sacn-bind 0.0.0.0 >> "..\logs\director.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
