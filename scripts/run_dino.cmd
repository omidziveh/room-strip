@echo off
rem Dino — the jump carried by brightness and timing.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python dino.py--count 42 --fps 40 --play --http-port 8092 --stats --ip 127.0.0.1 --port 21325 >> "..\logs\dino.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
