@echo off
setlocal
title Arm to the reference pose
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0go_to_reference.py" %*
echo.
pause
