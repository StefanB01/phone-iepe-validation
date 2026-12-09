@echo off
title Kinova EE IMU Monitor
color 0B

echo =============================================================
echo   KINOVA GEN3 - End-Effector IMU Monitor
echo   Records acceleration to CSV and displays real-time graph
echo =============================================================
echo.

set PYTHON_DIR=C:\Users\rtyuiop\PycharmProjects\Robot
set PYTHON_EXE=%PYTHON_DIR%\.venv\Scripts\python.exe
set SCRIPT=%PYTHON_DIR%\ee_imu_monitor.py

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python virtual environment not found at:
    echo         %PYTHON_EXE%
    pause & exit /b 1
)

if not exist "%SCRIPT%" (
    echo [ERROR] Script not found at:
    echo         %SCRIPT%
    pause & exit /b 1
)

echo Starting IMU Monitor and Android Bridge...
echo Open the catman app on your phone and tap Start.
echo Close the graph window to stop recording and exit.
echo.

cd /d "%PYTHON_DIR%"
"%PYTHON_EXE%" "%SCRIPT%" --ip 192.168.1.10 --username admin --password admin

echo.
echo IMU Monitor stopped.
pause
