@echo off
setlocal
title Validation V3 - all axes, vertical correction in the app (42 runs)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_MOUNTING=V3"
set "LAB_PLAN=vertical"
set "LAB_CORRECTION=phone_correction_vertical.json"
cd /d "%~dp0"
if not exist "%~dp0phone_correction_vertical.json" (
  echo phone_correction_vertical.json is missing. Run VERTICAL_CORRECTION.cmd --write first.
  pause
  exit /b 1
)
"%PY%" "%~dp0final_test.py" %*
echo.
pause
