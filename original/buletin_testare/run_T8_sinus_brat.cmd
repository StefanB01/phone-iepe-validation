@echo off
setlocal
rem T8 pre-check: sinus mic pe axa X a bazei Kinova, fara telefon.
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=C:\Users\rtyuiop\PycharmProjects\Robot\.venv\Scripts\python.exe"
echo Python: %PY%
echo.
echo PROBA REDUSA (jumatate de amplitudine) sau COMPLETA?
set /p "MODE=Scrie R pentru redusa, C pentru completa: "
set "SCALE=0.5"
if /I "%MODE%"=="C" set "SCALE=1.0"
"%PY%" "%~dp0kinova_sine_test.py" --scale %SCALE% %*
echo.
pause
