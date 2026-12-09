@echo off
setlocal EnableDelayedExpansion
set "ROOT=%~dp0"
set "PYTHON=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"

if not exist "%PYTHON%" (
  echo Nu gasesc runtime-ul Python: %PYTHON%
  echo Editeaza variabila PYTHON din acest fisier.
  pause
  exit /b 1
)

if not exist "%ADB%" (
  echo Nu gasesc ADB: %ADB%
  echo Verifica instalarea Android SDK Platform-Tools.
  pause
  exit /b 1
)

echo Verific telefonul si configurez tunelul USB...
"%ADB%" start-server >nul
"%ADB%" reverse tcp:8766 tcp:8766
if errorlevel 1 (
  echo.
  echo Telefonul nu este conectat sau nu a autorizat USB debugging.
  echo Deblocheaza telefonul, accepta autorizarea si incearca din nou.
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
echo ATENTIE: miscarea Kinova deplaseaza bratul intre X=0.233 m si X=0.666 m.
echo Verifica fixarea robotului, spatiul liber, unealta si accesul la oprirea de urgenta.
set /p "MOTION=Scrie MOVE pentru miscare + inregistrare, sau Enter doar pentru inregistrare: "
if /I "%MOTION%"=="MOVE" set "MOTION_ARGS=--enable-motion --motion-confirm MOVE --stop-after-motion --motion-sequence %ROOT%kinova_linear_sequence.json"

echo Pornesc loggerul Telefon + Kinova. Oprire si conversie: Escape
echo.
"%PYTHON%" "%ROOT%tools\high_rate_logger.py" --no-adb-reverse --launch-android --adb "%ADB%" --output "%CAPTURE%" %MOTION_ARGS% %*
set "RESULT=%errorlevel%"

echo.
if not "%RESULT%"=="0" echo Loggerul s-a oprit cu eroarea %RESULT%, dar incerc conversia datelor salvate.

if exist "%CAPTURE%" (
  echo Convertesc toate datele SQLite in CSV brut...
  "%PYTHON%" "%ROOT%tools\sqlite_capture_to_csv.py" "%CAPTURE%" --output "%CSV%"
  if errorlevel 1 (
    echo Conversia CSV bruta a esuat.
  ) else (
    echo CSV brut creat: %CSV%
  )

  echo Incerc si CSV-ul Telefon-Kinova filtrat si aliniat...
  "%PYTHON%" "%ROOT%tools\export_live_capture.py" "%CAPTURE%" --output "%ALIGNED_CSV%"
  if errorlevel 1 (
    echo CSV-ul aliniat nu a fost creat: lipseste una dintre surse sau sunt prea putine date.
  ) else (
    echo CSV aliniat creat: %ALIGNED_CSV%
  )
)
pause
exit /b %RESULT%
