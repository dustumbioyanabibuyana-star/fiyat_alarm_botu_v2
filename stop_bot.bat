@echo off
chcp 65001 > nul
title Fiyat Alarm Botu - Durdurucu

echo ========================================================
echo         FIYAT ALARM BOTU - DURDURUCU
echo ========================================================
echo.
echo [*] Arka planda calisan Fiyat Alarm Botu araniyor...

taskkill /F /FI "IMAGENAME eq pythonw.exe" 2>nul
taskkill /F /FI "WINDOWTITLE eq Fiyat Alarm Botu*" 2>nul

echo.
echo [OK] Fiyat Alarm Botu durduruldu.
echo ========================================================
pause
