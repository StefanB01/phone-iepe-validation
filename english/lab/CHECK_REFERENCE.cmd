@echo off
setlocal
title Reference check - 60 s at rest
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0check_reference.py" %*
echo.
pause
