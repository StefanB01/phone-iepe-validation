@echo off
setlocal
title Remountings - 5 mountings, automatic probes
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remountings.py" %*
echo.
pause
