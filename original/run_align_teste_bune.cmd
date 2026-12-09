@echo off
setlocal
set "PYTHON=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "SCRIPT=C:\Users\rtyuiop\Documents\catmaneasy\tools\align_correlate_accelerometers.py"
set "INPUT=C:\Users\rtyuiop\PycharmProjects\Robot\teste bune"

"%PYTHON%" "%SCRIPT%" --input-dir "%INPUT%" --output-dir "%INPUT%\rezultate_aliniere" %*
if errorlevel 1 (
  echo.
  echo Procesarea a esuat.
  pause
  exit /b 1
)

echo.
echo Procesarea s-a terminat. Rezultatele sunt in:
echo %INPUT%\rezultate_aliniere
pause
