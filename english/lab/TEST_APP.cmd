@echo off
setlocal
title Test of the app with correction (the arm does not move)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0test_app_correction.py" %*
echo.
pause
