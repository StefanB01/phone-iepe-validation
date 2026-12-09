@echo off
setlocal
title Monitorizare referinta in repaus (bratul nu se misca)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0monitor_referinta.py" 180
echo.
pause
