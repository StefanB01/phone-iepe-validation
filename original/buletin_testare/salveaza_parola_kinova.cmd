@echo off
setlocal
title Salveaza autentificarea Kinova (o singura data)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%PY%" "%~dp0credentiale.py" salveaza
pause
