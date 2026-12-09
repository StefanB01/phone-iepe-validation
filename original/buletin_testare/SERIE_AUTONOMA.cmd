@echo off
setlocal
title Serie autonoma - probe repetate fara interventie
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0serie_autonoma.py" %*
echo.
pause
