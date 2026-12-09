@echo off
setlocal
title Final validation V2 (new mounting) - the app corrects, compared with the reference
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_MOUNTING=V2"
cd /d "%~dp0"
"%PY%" "%~dp0final_test.py" %*
echo.
pause
