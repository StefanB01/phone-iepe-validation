@echo off
setlocal
title Laboratory day - AUTONOMOUS MODE
rem The whole day without questions: one confirmation at the start, a countdown before every motion.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0lab_day.py" --autonomous %*
echo.
pause
