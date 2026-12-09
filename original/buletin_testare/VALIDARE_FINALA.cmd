@echo off
setlocal
title Validarea finala - aplicatia corecteaza, comparat cu referinta
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0validare_finala.py" %*
echo.
pause
