@echo off
setlocal
title Bratul in pozitia de referinta
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0du_te_referinta.py" %*
echo.
pause
