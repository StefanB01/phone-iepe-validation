@echo off
setlocal
title Laboratory day - calibrations and validation probes
rem All calibrations and probes of the protocol, in order, resuming where you stopped.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
if /I "%~1"=="--stationary" (
  "%PY%" "%~dp0automatic_rest.py"
  exit /b
)
"%PY%" "%~dp0lab_day.py" %*
echo.
pause
