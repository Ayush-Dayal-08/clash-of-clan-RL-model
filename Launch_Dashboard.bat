@echo off
title COC Farm Analytics Dashboard
cd /d "%~dp0"
echo Starting Clash of Clans Farm Analytics Dashboard...
start "" pythonw dashboard.py
exit
