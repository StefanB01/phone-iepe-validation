@echo off
setlocal
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
echo Check of the long lines. The arm does NOT move.
"%PY%" "%~dp0long_line.py"
echo.
pause
