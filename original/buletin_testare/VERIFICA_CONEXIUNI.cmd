@echo off
setlocal
title Verificarea conexiunilor (bratul nu se misca)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0verifica_conexiuni.py" %*
echo.
pause
