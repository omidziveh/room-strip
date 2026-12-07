@echo off
rem Cooldown rainbow band.
rem Restart loop: a mode dying must never leave the strip stuck on a stale frame.
cd /d "%~dp0..\engine"
if not exist "..\logs" mkdir "..\logs"
:loop
python rainbow.py--band cool --stats >> "..\logs\gamebow.log" 2>&1
timeout /t 3 /nobreak >nul
goto loop
