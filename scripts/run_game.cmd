@echo off
rem LED-dot — passive one-dimensional survival.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python game.py--count 42 --fps 40 --stats --ip 127.0.0.1 --port 21325 >> "..\logs\game.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
