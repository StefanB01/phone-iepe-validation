@echo off
setlocal
rem T8 with the phone on the arm: the phone logger runs in another window, then the sine.
set "ROOT=%~dp0..\"
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%T"
set "CAP=%~dp0data\T8_phone_%STAMP%.sqlite3"
echo Preparing the phone (USB, ADB reverse 8766)...
"%ADB%" start-server >nul
"%ADB%" reverse tcp:8766 tcp:8766
if errorlevel 1 (
  echo The phone does not answer on USB. Unlock it and accept USB debugging, then start again.
  pause
  exit /b 1
)
echo Starting the phone logger for 6 minutes, in another window...
start "Phone logger T8" cmd /c ""%PY%" "%ROOT%tools\high_rate_logger.py" --no-adb-reverse --launch-android --adb "%ADB%" --disable-kinova --duration 360 --output "%CAP%" & "%PY%" "%ROOT%tools\sqlite_capture_to_csv.py" "%CAP%""
timeout /t 8 >nul
echo.
echo Now the T8 probe. Finish the questions in less than 3 minutes, so that the logger records the whole motion.
"%PY%" "%~dp0kinova_sine_test.py" --scale 0.5 %*
echo.
echo The phone logger stops by itself after 6 minutes and writes the CSV next to the SQLite file.
pause
