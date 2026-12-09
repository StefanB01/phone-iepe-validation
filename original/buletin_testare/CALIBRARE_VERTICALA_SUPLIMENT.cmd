@echo off
setlocal
title Calibrare verticala - supliment Z6-Z8 (banda 20-28 Hz)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remontari.py" --plan vertical --montaje 8 %*
echo.
pause
