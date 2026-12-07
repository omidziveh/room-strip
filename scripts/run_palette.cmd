@echo off
rem Palette watcher — album art dominant colours for dance.py.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python palette.py>> "..\logs\palette.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
