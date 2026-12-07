@echo off
rem Control page — the phone remote, one page on the LAN.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python control.py>> "..\logs\control.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
