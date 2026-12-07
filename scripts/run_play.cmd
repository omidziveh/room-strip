@echo off
rem LED-dot, played by a human.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python game.py--count 42 --fps 40 --play --http-port 8091 --stats >> "..\logs\play.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
