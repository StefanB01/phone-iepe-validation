@echo off
setlocal
title Coeficienti noi pentru axa z (din liniile verticale)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0corectie_verticala.py" %*
echo.
pause
