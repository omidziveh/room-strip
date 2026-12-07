@echo off
rem Screen mirror — the monitor becomes the strip.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python screen.py--mode bottom --sample 0.28 --skip 0.045 --envk 0.8 --gain 1.1 --smooth 0.5 --sat 1.55 --contrast 1.35 --wb 1.0,1.0,0.70 --stats --ip 127.0.0.1 --port 21325 >> "..\logs\screen.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
