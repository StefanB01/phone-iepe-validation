@echo off
setlocal
title Validarea finala V2 (montaj nou) - aplicatia corecteaza, comparat cu referinta
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_MONTAJ=V2"
cd /d "%~dp0"
"%PY%" "%~dp0validare_finala.py" %*
echo.
pause
