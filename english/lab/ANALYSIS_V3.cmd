@echo off
setlocal
title Analysis of the V3 validation (vertical)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_CORRECTION=phone_correction_vertical.json"
cd /d "%~dp0"
for /f "delims=" %%f in ('dir /b /o-d "data\final_test_*_V3.json"') do (set "PROG=data\%%f" & goto :found)
echo The V3 progress file was not found.
pause
exit /b 1
:found
"%PY%" "%~dp0final_test_analysis.py" "%PROG%" %*
echo.
pause
