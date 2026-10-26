@echo off
title Fiyat Alarm Botu - Ofis ve Yeni Bilgisayar Ilk Kurulum Sihirbazi

echo ========================================================
echo   FIYAT ALARM BOTU - OFIS / YENI BILGISAYAR KURULUMU
echo ========================================================
echo.

cd /d "%~dp0"

:: 1. Python Bul
set "PY_CMD="

if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
    goto py_ready
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=python"
    goto py_ready
)

where py >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=py -3"
    goto py_ready
)

if exist "%LOCALAPPDATA%\Programs\Python" (
    for /f "delims=" %%I in ('dir /b /ad /o-n "%LOCALAPPDATA%\Programs\Python\Python3*" 2^>nul') do (
        if exist "%LOCALAPPDATA%\Programs\Python\%%I\python.exe" (
            set "PY_CMD=%LOCALAPPDATA%\Programs\Python\%%I\python.exe"
            goto py_ready
        )
    )
)

:py_ready
if not defined PY_CMD (
    echo [HATA] Python bu bilgisayarda bulunamadi!
    echo.
    echo Lutfen https://www.python.org/downloads/ adresinden Python indirin.
    echo Kurulum sirasinda Add python.exe to PATH secenegini isaretlemeyi UNUTMAYIN!
    echo.
    pause
    exit /b 1
)

echo [*] Python tespit edildi: %PY_CMD%
echo.

:: 2. config.yaml Kontrolu
if not exist "config.yaml" (
    if exist "config.example.yaml" (
        echo [*] config.yaml bulunamadi, ornek sablon kopyalaniyor...
        copy /y "config.example.yaml" "config.yaml" >nul
        echo [OK] config.yaml hazirlandi.
    )
)

:: 3. Kutuphanelerin Kurulumu
echo [*] Gerekli Python kutuphaneleri yukleniyor...
"%PY_CMD%" -m pip install --upgrade pip
"%PY_CMD%" -m pip install -r requirements.txt

if %errorlevel% neq 0 (
    echo.
    echo [UYARI] Genel yukleme yetki veya sistem kisitlamasi nedeniyle basarisiz oldu.
    echo [*] Izole sanal ortam olusturuluyor...
    "%PY_CMD%" -m venv .venv
    if exist ".venv\Scripts\python.exe" (
        .venv\Scripts\python.exe -m pip install --upgrade pip
        .venv\Scripts\python.exe -m pip install -r requirements.txt
    )
)

echo.
echo [*] Dogrulama testi yapiliyor...
"%PY_CMD%" -c "import yaml, requests, bs4, colorama, curl_cffi, matplotlib, fastapi, uvicorn, jinja2, httpx; print('[OK] Tum gerekli kutuphaneler basariyla calisiyor!')"

echo.
echo ========================================================
echo   [TEBRIKLER] Kurulum basariyla tamamlandi!
echo   Artik run_bot.bat dosyasini calistirabilirsiniz.
echo ========================================================
echo.
pause
