@echo off
chcp 65001 > nul
title Fiyat Alarm Botu - Vatan / MediaMarkt / Amazon / Teknosa

echo ========================================================
echo         FIYAT ALARM BOTU - BASLATICI
echo ========================================================
echo.

:: 1. Python kurulum kontrolu
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi! Lutfen Python yukleyin ve sistem PATH'ine ekleyin.
    echo.
    pause
    exit /b 1
)

:: 2. Calisma dizinini bu bat dosyasinin bulundugu klasor yap
cd /d "%~dp0"

:: 3. Yapilandirma dosyasi kontrolu
if not exist "config.yaml" (
    echo [UYARI] config.yaml bulunamadi!
)

:: 4. Gerekli kutuphanelerin kontrolu
python -c "import requests, bs4, yaml, curl_cffi, colorama" >nul 2>nul
if %errorlevel% neq 0 (
    echo [*] Gerekli Python kutuphaneleri eksik, yukleniyor requirements.txt ...
    python -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo.
        echo [HATA] Kutuphaneler yuklenemedi!
        echo Lutfen su komutu manuel calistirin: python -m pip install -r requirements.txt
        echo.
        pause
        exit /b 1
    )
    echo [*] Kutuphaneler basariyla yuklendi.
    echo.
)

:: 5. Botu calistir
echo [*] Fiyat Alarm Botu baslatiliyor...
echo [*] Durdurmak icin bu pencerede Ctrl + C tuslarina basabilirsiniz.
echo.

python main.py %*

echo.
echo ========================================================
echo Bot calismayi tamamladi veya sonlandirildi.
echo ========================================================
pause
