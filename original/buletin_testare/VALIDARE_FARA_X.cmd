@echo off
setlocal
title Validare finala - rularile fara canalul X (T2V r3, T8V x si z)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_REF_SKIP=X"
set "LAB_DOAR=T2V_r3,T8V_x,T8V_z"
cd /d "%~dp0"
"%PY%" "%~dp0validare_finala.py" %*
echo.
pause
