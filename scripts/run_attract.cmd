@echo off
rem Attract loop — a demo reel for a strip nobody is looking at.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python attract.py--native --stats >> "..\logs\attract.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
