@echo off
chcp 65001 > nul
title Fiyat Alarm Botu - Alarm Test Araci
cd /d "%~dp0"
python test_alarm.py
echo.
pause
