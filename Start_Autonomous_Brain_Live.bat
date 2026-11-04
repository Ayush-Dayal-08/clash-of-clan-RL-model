@echo off
title Autonomous Village Brain - 24/7 Live Autonomous Mode
set "PYTHON_EXE=C:\Users\91980\AppData\Local\Programs\Python\Python311\python.exe"
set "PATH=C:\Users\91980\AppData\Local\Programs\Python\Python311;C:\Users\91980\AppData\Local\Programs\Python\Python311\Scripts;%PATH%"
cd /d "C:\Users\91980\Desktop\bluestacks"
echo ========================================================
echo       STARTING 24/7 AUTONOMOUS VILLAGE BRAIN (LIVE)
echo       Connecting to BlueStacks ^& Supercell ID Switcher
echo       Press Ctrl+C to stop safely at any time.
echo ========================================================
if exist "%PYTHON_EXE%" (
    "%PYTHON_EXE%" main.py --live %*
) else (
    python main.py --live %*
)
echo.
pause
