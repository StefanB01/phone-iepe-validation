@echo off
setlocal
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
echo Candidati: A (x 0.25, z 0.37), B (x 0.40, z 0.30), C (x 0.30, z 0.20). Bratul merge singur in pozitie.
set /p "NUME=Candidatul (A, B sau C): "
"%PY%" "%~dp0kinova_pose_ref.py" candidat %NUME%
echo.
pause
