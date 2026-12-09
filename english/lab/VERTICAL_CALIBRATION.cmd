@echo off
setlocal
title Vertical calibration - 5 mountings, T2 and the vertical line T3Z
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remountings.py" --plan vertical %*
echo.
pause
