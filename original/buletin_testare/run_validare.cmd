@echo off
setlocal
rem Validare: o rulare dintr-un bloc al protocolului (T0, T7, T2, T3, T8, T4, T5, T9).
rem Fara argumente, scriptul intreaba blocul si rularea. Exemple:
rem   run_validare.cmd T2 --run 3
rem   run_validare.cmd T3 --run 1 --viteza 0.10
rem   run_validare.cmd T8 --run 1 --axa z
rem   run_validare.cmd T2 --run 1 --plan   (doar planul, bratul nu se misca)
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%PY%" "%~dp0ruleaza_validare.py" %*
echo.
pause
