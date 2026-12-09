@echo off
setlocal
title Final validation - the app corrects, compared with the reference
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0final_test.py" %*
echo.
pause
