@echo off
setlocal
title Ziua de laborator - MOD AUTONOM
rem Toata ziua fara intrebari: o confirmare la inceput, numaratoare inversa inainte de fiecare miscare.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0ziua_laborator.py" --autonom %*
echo.
pause
