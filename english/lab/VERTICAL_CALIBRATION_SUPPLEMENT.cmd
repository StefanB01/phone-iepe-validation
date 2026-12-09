@echo off
setlocal
title Vertical calibration - supplement Z6-Z8 (band 20-28 Hz)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remountings.py" --plan vertical --mountinge 8 %*
echo.
pause
