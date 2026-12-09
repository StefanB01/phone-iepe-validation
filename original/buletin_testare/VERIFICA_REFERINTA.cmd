@echo off
setlocal
title Verificare referinta - 60 s in repaus
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0verifica_referinta.py" %*
echo.
pause
