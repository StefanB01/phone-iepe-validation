@echo off
setlocal
title Ziua de laborator - calibrari si probe de validare
rem Toate calibrarile si probele protocolului, in ordine, cu reluare de unde ai ramas.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0"
if /I "%~1"=="--stationary" (
  "%PY%" "%~dp0repaus_automat.py"
  exit /b
)
"%PY%" "%~dp0ziua_laborator.py" %*
echo.
pause
