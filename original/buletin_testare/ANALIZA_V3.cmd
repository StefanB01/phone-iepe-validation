@echo off
setlocal
title Analiza validarii V3 (verticala)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_CORECTIE=corectie_telefon_verticala.json"
cd /d "%~dp0"
for /f "delims=" %%f in ('dir /b /o-d "date\validare_finala_*_V3.json"') do (set "PROG=date\%%f" & goto :found)
echo Nu gasesc progresul V3.
pause
exit /b 1
:found
"%PY%" "%~dp0validare_finala_analiza.py" "%PROG%" %*
echo.
pause
