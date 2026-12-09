@echo off
setlocal
title Monitorizare referinta 60 s (bratul nu se misca)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0monitor_referinta.py" 60
echo.
pause
