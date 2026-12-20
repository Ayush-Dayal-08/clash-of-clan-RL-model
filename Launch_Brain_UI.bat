@echo off
title Autonomous Village Brain 2.0 — Cognitive Command Center
color 0b
cls

echo ========================================================================
echo        CLASH OF CLANS: AUTONOMOUS VILLAGE BRAIN 2.0 (GUI)
echo             Universal Clock • 5-Account Sink Radar • Motors
echo ========================================================================
echo.

cd /d "%~dp0"

:: 1. Detect Python Executable (Works across all Windows & RDP profiles)
set "PYTHON_EXE="
if exist "C:\Users\91980\AppData\Local\Programs\Python\Python311\python.exe" (
    set "PYTHON_EXE=C:\Users\91980\AppData\Local\Programs\Python\Python311\python.exe"
) else (
    where python >nul 2>nul
    if %ERRORLEVEL% EQU 0 (
        set "PYTHON_EXE=python"
    )
)

if "%PYTHON_EXE%"=="" (
    color 0c
    echo [ERROR] Python was not found on this system!
    echo Please install Python 3.10+ or ensure Python is on your PATH.
    pause
    exit /b 1
)

echo [INFO] Using Python: %PYTHON_EXE%
echo [INFO] Starting Brain Command Center Dashboard...
echo.

"%PYTHON_EXE%" brain_gui.py %*

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [WARNING] Brain GUI exited with return code %ERRORLEVEL%.
    pause
)
