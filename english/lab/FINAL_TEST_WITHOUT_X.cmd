@echo off
setlocal
title Final validation - the runs without the X channel (T2V r3, T8V x and z)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_REF_SKIP=X"
set "LAB_ONLY=T2V_r3,T8V_x,T8V_z"
cd /d "%~dp0"
"%PY%" "%~dp0final_test.py" %*
echo.
pause
