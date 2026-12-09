@echo off
setlocal
title Save the Kinova login (once)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%PY%" "%~dp0credentials.py" save
pause
