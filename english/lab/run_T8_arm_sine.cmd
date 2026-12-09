@echo off
setlocal
rem T8 pre-check: small sine along the X axis of the Kinova base, without the phone.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=C:\Users\rtyuiop\PycharmProjects\Robot\.venv\Scripts\python.exe"
echo Python: %PY%
echo.
echo REDUCED PROBE (half amplitude) or FULL?
set /p "MODE=Type R for reduced, F for full: "
set "SCALE=0.5"
if /I "%MODE%"=="C" set "SCALE=1.0"
"%PY%" "%~dp0kinova_sine_test.py" --scale %SCALE% %*
echo.
pause
