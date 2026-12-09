@echo off
setlocal
title Test aplicatie cu corectie (bratul nu se misca)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0test_aplicatie_corectie.py" %*
echo.
pause
