@echo off
setlocal
title Reference monitoring at rest (the arm does not move)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0monitor_reference.py" 180
echo.
pause
