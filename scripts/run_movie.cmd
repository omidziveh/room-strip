@echo off
rem Movie watch — the strip is the screen mirror while a player runs.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python movie_watch.py>> "..\logs\movie.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
