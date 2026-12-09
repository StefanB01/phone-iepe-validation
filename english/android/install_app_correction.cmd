@echo off
setlocal
title Phone app with the band correction
rem Builds the app (300 Hz + band correction), installs it and copies the coefficients to the phone.
rem The app always sends the raw data too; without the coefficient file it sends only the raw data, as before.
rem Copy of the app without correction: lab\backup_before_live_correction_*\MainActivity.java (not in this repository)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_native.ps1"
if errorlevel 1 (
  echo The build failed. The app on the phone did not change.
  pause
  exit /b 1
)
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
"%ADB%" start-server >nul
echo The phone must be unlocked, connected over USB, with USB debugging allowed.
"%ADB%" install -r "%~dp0build\manual\catman-accelerometer-debug.apk"
if errorlevel 1 (
  echo The installation failed. Check the phone and start again.
  pause
  exit /b 1
)
set "DEST=/sdcard/Android/data/ro.catmaneasy.sensor/files"
"%ADB%" shell mkdir -p %DEST%
"%ADB%" push "%~dp0..\lab\phone_correction.json" %DEST%/phone_correction.json
if errorlevel 1 (
  echo Copying the coefficients failed: the app will send only raw data.
  pause
  exit /b 1
)
"%ADB%" shell ls -l %DEST%/phone_correction.json
echo.
echo Done. In the app, below the sample rate, it must show "Correction: <data> (601 taps)".
echo The first 2 seconds after the start have no corrected data (the filter window fills).
pause
