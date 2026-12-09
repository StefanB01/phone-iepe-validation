@echo off
setlocal
title Aplicatia telefonului cu corectia pe benzi
rem Construieste aplicatia (300 Hz + corectia pe benzi), o instaleaza si copiaza coeficientii pe telefon.
rem Aplicatia trimite mereu si datele brute; fara fisierul de coeficienti trimite doar datele brute, ca inainte.
rem Copia aplicatiei fara corectie: buletin_testare\backup_inainte_de_corectie_live_*\MainActivity.java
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
set "DEST=/sdcard/Android/data/ro.catmaneasy.sensor/files"
"%ADB%" shell mkdir -p %DEST%
"%ADB%" push "%~dp0..\buletin_testare\corectie_telefon.json" %DEST%/corectie_telefon.json
if errorlevel 1 (
  echo Copierea coeficientilor a esuat: aplicatia va trimite doar date brute.
  pause
  exit /b 1
)
"%ADB%" shell ls -l %DEST%/corectie_telefon.json
echo.
echo Gata. In aplicatie, sub rata de esantionare, trebuie sa scrie "Correction: <data> (601 taps)".
echo Primele 2 secunde dupa pornire nu au date corectate (fereastra filtrului se umple).
pause
