@echo off
setlocal
title Aplicatia telefonului la 300 Hz
rem Construieste aplicatia catman Accelerometer cu 300 Hz si o instaleaza pe telefon prin USB.
rem Varianta de 400 Hz (sursa si APK) e pastrata in android\backup_400Hz_20261127.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_native.ps1"
if errorlevel 1 (
  echo Construirea a esuat. Aplicatia de pe telefon nu s-a schimbat.
  pause
  exit /b 1
)
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
"%ADB%" start-server >nul
echo Telefonul trebuie sa fie deblocat, conectat prin USB, cu USB debugging permis.
"%ADB%" install -r "%~dp0build\manual\catman-accelerometer-debug.apk"
if errorlevel 1 (
  echo Instalarea a esuat. Verifica telefonul si porneste din nou.
  pause
  exit /b 1
)
echo.
echo Instalat. Deschide aplicatia: pe ecran trebuie sa scrie "raw requested at 300 Hz",
echo iar rata instantanee sa fie in jur de 300 Hz cand streamul porneste.
pause
