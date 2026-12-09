@echo off
setlocal
title Validare V3 - toate axele, corectia verticala in aplicatie (42 rulari)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "LAB_MONTAJ=V3"
set "LAB_PLAN=vertical"
set "LAB_CORECTIE=corectie_telefon_verticala.json"
cd /d "%~dp0"
if not exist "%~dp0corectie_telefon_verticala.json" (
  echo Lipseste corectie_telefon_verticala.json. Ruleaza intai CORECTIE_VERTICALA.cmd --scrie.
  pause
  exit /b 1
)
"%PY%" "%~dp0validare_finala.py" %*
echo.
pause
