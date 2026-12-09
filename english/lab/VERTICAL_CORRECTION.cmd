@echo off
setlocal
title New coefficients for the z axis (from the vertical lines)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
"%PY%" "%~dp0vertical_correction.py" %*
echo.
pause
