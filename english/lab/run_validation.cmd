@echo off
setlocal
rem Validation: one run of a block of the protocol (T0, T7, T2, T3, T8, T4, T5, T9).
rem Without arguments, the script asks for the block and the run. Examples:
rem   run_validation.cmd T2 --run 3
rem   run_validation.cmd T3 --run 1 --speed 0.10
rem   run_validation.cmd T8 --run 1 --axis z
rem   run_validation.cmd T2 --run 1 --plan   (only the plan, the arm does not move)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%PY%" "%~dp0run_validation.py" %*
echo.
pause
