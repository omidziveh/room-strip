@echo off
rem Music mode — audio-reactive spectrum, palette from album art.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python dance.py--scheme palette --wb 1.0,1.0,0.70 --ip 127.0.0.1 --port 21325 >> "..\logs\dance.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
