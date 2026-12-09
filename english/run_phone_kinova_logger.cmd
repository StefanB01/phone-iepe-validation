@echo off
setlocal EnableDelayedExpansion
set "ROOT=%~dp0"
set "PYTHON=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"

if not exist "%PYTHON%" (
  echo Python runtime not found: %PYTHON%
  echo Edit the PYTHON variable in this file.
  pause
  exit /b 1
)

if not exist "%ADB%" (
  echo ADB not found: %ADB%
  echo Check the installation of the Android SDK Platform-Tools.
  pause
  exit /b 1
)

echo Checking the phone and setting up the USB tunnel...
"%ADB%" start-server >nul
"%ADB%" reverse tcp:8766 tcp:8766
if errorlevel 1 (
  echo.
  echo The phone is not connected or did not authorize USB debugging.
  echo Unlock the phone, accept the authorization and try again.
  pause
  exit /b 1
)

for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%T"
if not exist "%ROOT%captures" mkdir "%ROOT%captures"
set "CAPTURE=%ROOT%captures\phone_kinova_%STAMP%.sqlite3"
set "CSV=%ROOT%captures\phone_kinova_%STAMP%.csv"
set "ALIGNED_CSV=%ROOT%captures\phone_kinova_%STAMP%_aligned.csv"
set "MOTION_ARGS="

echo.
echo CAUTION: the Kinova motion moves the arm between X=0.233 m and X=0.666 m.
echo Check the robot fixing, the free space, the tool and the access to the emergency stop.
set /p "MOTION=Type MOVE for motion + recording, or Enter for recording only: "
if /I "%MOTION%"=="MOVE" set "MOTION_ARGS=--enable-motion --motion-confirm MOVE --stop-after-motion --motion-sequence %ROOT%kinova_linear_sequence.json"

echo Starting the Phone + Kinova logger. Stop and conversion: Escape
echo.
"%PYTHON%" "%ROOT%tools\high_rate_logger.py" --no-adb-reverse --launch-android --adb "%ADB%" --output "%CAPTURE%" %MOTION_ARGS% %*
set "RESULT=%errorlevel%"

echo.
if not "%RESULT%"=="0" echo The logger stopped with error %RESULT%, but I try to convert the saved data.

if exist "%CAPTURE%" (
  echo Converting all SQLite data to raw CSV...
  "%PYTHON%" "%ROOT%tools\sqlite_capture_to_csv.py" "%CAPTURE%" --output "%CSV%"
  if errorlevel 1 (
    echo The raw CSV conversion failed.
  ) else (
    echo Raw CSV created: %CSV%
  )

  echo Trying the filtered and aligned Phone-Kinova CSV too...
  "%PYTHON%" "%ROOT%tools\export_live_capture.py" "%CAPTURE%" --output "%ALIGNED_CSV%"
  if errorlevel 1 (
    echo The aligned CSV was not created: one of the sources is missing or there are too few data.
  ) else (
    echo Aligned CSV created: %ALIGNED_CSV%
  )
)
pause
exit /b %RESULT%
