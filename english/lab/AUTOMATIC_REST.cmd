@echo off
setlocal
cd /d "%~dp0"
set "PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python.exe"
"%PY%" "%~dp0automatic_rest.py" %*
exit /b %errorlevel%
