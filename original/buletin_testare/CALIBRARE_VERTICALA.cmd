@echo off
setlocal
title Calibrare verticala - 5 montaje, T2 si linia verticala T3Z
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remontari.py" --plan vertical %*
echo.
pause
