@echo off
setlocal
set "PY=C:\Users\rtyuiop\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
echo Candidates: A (x 0.25, z 0.37), B (x 0.40, z 0.30), C (x 0.30, z 0.20). The arm moves to the pose by itself.
set /p "NAME=Candidate (A, B or C): "
"%PY%" "%~dp0kinova_pose_ref.py" candidate %NAME%
echo.
pause
