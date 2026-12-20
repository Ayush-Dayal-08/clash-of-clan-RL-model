@echo off
title Clash of Clans Smart Autoclicker
cd /d "%~dp0"

set PYTHON_PATH="C:\Users\91980\AppData\Local\Programs\Python\Python311\python.exe"

if exist %PYTHON_PATH% (
    %PYTHON_PATH% autoclicker.py
) else (
    python autoclicker.py
)

if %errorlevel% neq 0 (
    echo.
    echo [Error] Autoclicker exited with an error.
    pause
)
