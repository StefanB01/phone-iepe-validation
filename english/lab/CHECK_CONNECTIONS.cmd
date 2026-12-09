@echo off
setlocal
title Connection check (the arm does not move)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0check_connections.py" %*
echo.
pause
