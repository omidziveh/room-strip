@echo off
rem Beat The Light — rhythm on one axis.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python beat.py>> "..\logs\beat.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
