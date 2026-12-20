@echo off
title Fresh Brain — 24/7 Single-Account Autonomous Village Manager
color 0a
cls

echo ========================================================================
echo       FRESH BRAIN — 24/7 SINGLE-ACCOUNT AUTONOMOUS VILLAGE MANAGER
echo      Independent OS Wall-Clock • Always-Full Storages • Flow Map
echo ========================================================================
echo.

cd /d "%~dp0"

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
    pause
    exit /b 1
)

echo Launching Fresh Brain Control Center...
"%PYTHON_EXE%" run_fresh_brain.py %*
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [Fresh Brain exited with code %ERRORLEVEL%]
    pause
)
