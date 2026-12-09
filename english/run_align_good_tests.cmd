@echo off
setlocal
set "PYTHON=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "SCRIPT=C:\Users\rtyuiop\Documents\catmaneasy\tools\align_correlate_accelerometers.py"
set "INPUT=C:\Users\rtyuiop\PycharmProjects\Robot\teste bune"

"%PYTHON%" "%SCRIPT%" --input-dir "%INPUT%" --output-dir "%INPUT%\alignment_results" %*
if errorlevel 1 (
  echo.
  echo The processing failed.
  pause
  exit /b 1
)

echo.
echo The processing is done. The results are in:
echo %INPUT%\alignment_results
pause
