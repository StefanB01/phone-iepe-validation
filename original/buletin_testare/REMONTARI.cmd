@echo off
setlocal
title Remontari - 5 montaje, probe automate
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0remontari.py" %*
echo.
pause
