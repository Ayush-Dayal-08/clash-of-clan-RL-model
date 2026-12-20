@echo off
title COC Farm Analytics Web Dashboard
cd /d "%~dp0"
echo Starting Clash of Clans Farm Analytics Web Server on port 5050...
start "" python dashboard.py --web
timeout /t 2 >nul
start http://127.0.0.1:5050
exit
