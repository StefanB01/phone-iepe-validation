@echo off
setlocal
title Autonomous series - repeated probes without intervention
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0autonomous_series.py" %*
echo.
pause
