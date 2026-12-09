@echo off
setlocal
title Phone app at 300 Hz
rem Builds the catman Accelerometer app at 300 Hz and installs it on the phone over USB.
rem The 400 Hz variant (source and APK) was kept in android\backup_400Hz_20261127 (not in this repository).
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
echo.
echo Installed. Open the app: the screen must show "raw requested at 300 Hz",
echo and the instantaneous rate must be about 300 Hz when the stream starts.
pause
