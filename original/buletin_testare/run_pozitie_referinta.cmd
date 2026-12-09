@echo off
setlocal
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%PY%" "%~dp0kinova_pose_ref.py" du-te
echo.
pause
