@echo off
setlocal
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
echo Verificarea liniilor lungi. Bratul NU se misca.
"%PY%" "%~dp0linie_lunga.py"
echo.
pause
