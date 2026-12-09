@echo off
setlocal
rem T8 cu telefonul pe brat: loggerul telefonului ruleaza in alta fereastra, apoi sinusul.
set "ROOT=%~dp0..\"
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%T"
set "CAP=%~dp0date\T8_telefon_%STAMP%.sqlite3"
echo Pregatesc telefonul (USB, ADB reverse 8766)...
"%ADB%" start-server >nul
"%ADB%" reverse tcp:8766 tcp:8766
if errorlevel 1 (
  echo Telefonul nu raspunde pe USB. Deblocheaza-l si accepta USB debugging, apoi porneste din nou.
  pause
  exit /b 1
)
echo Pornesc loggerul telefonului pentru 6 minute, in alta fereastra...
start "Logger telefon T8" cmd /c ""%PY%" "%ROOT%tools\high_rate_logger.py" --no-adb-reverse --launch-android --adb "%ADB%" --disable-kinova --duration 360 --output "%CAP%" & "%PY%" "%ROOT%tools\sqlite_capture_to_csv.py" "%CAP%""
timeout /t 8 >nul
echo.
echo Acum proba T8. Termina intrebarile in mai putin de 3 minute, ca loggerul sa prinda toata miscarea.
"%PY%" "%~dp0kinova_sine_test.py" --scale 0.5 %*
echo.
echo Loggerul telefonului se opreste singur dupa 6 minute si scrie CSV-ul langa SQLite.
pause
