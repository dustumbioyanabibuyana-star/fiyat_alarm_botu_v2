@echo off
title Fiyat Alarm Botu - Vatan / MediaMarkt / Amazon / Teknosa / Incehesap / Itopya / Hepsiburada

echo ========================================================
echo         FIYAT ALARM BOTU - SUPERVISOR BASLATICI
echo ========================================================
echo.

:: 1. Calisma dizinini bu bat dosyasinin bulundugu klasor yap
cd /d "%~dp0"

:: 2. Python yorumlayicisini otomatik bul
set "PY_CMD="

if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
    goto :py_ready
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=python"
    goto :py_ready
)

where py >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=py -3"
    goto :py_ready
)

if exist "%LOCALAPPDATA%\Programs\Python" (
    for /f "delims=" %%I in ('dir /b /ad /o-n "%LOCALAPPDATA%\Programs\Python\Python3*" 2^>nul') do (
        if exist "%LOCALAPPDATA%\Programs\Python\%%I\python.exe" (
            set "PY_CMD=%LOCALAPPDATA%\Programs\Python\%%I\python.exe"
            goto :py_ready
        )
    )
)

:py_ready
if not defined PY_CMD (
    echo [HATA] Bu bilgisayarda Python yuklu bulunamadi!
    echo.
    echo Lutfen https://www.python.org/downloads/ adresinden Python indirin ve kurun.
    echo ONEMLI: Kurulum sirasinda Add python.exe to PATH secenegini mutlaka ISARETLEYIN!
    echo.
    pause
    exit /b 1
)

:: 3. Yapilandirma dosyasi kontrolu
if not exist "config.yaml" (
    if exist "config.example.yaml" (
        echo [*] config.yaml bulunamadi, config.example.yaml sablonundan olusturuluyor...
        copy /y "config.example.yaml" "config.yaml" >nul
    ) else (
        echo [UYARI] config.yaml bulunamadi!
    )
)

:: 4. Otomatik Bagimlilik Kontrolu - Ofis bilgisayarinda eksik paketleri yukler
"%PY_CMD%" -c "import yaml, requests, bs4, colorama, curl_cffi, matplotlib" >nul 2>nul
if %errorlevel% neq 0 (
    echo.
    echo ========================================================
    echo [*] Gerekli Python kutuphaneleri eksik tespit edildi.
    echo [*] Paketler otomatik kuruluyor - bu islem sadece ilk seferde yapilir...
    echo ========================================================
    echo.
    "%PY_CMD%" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo.
        echo [UYARI] Genel yukleme basarisiz oldu veya yetki yetmedi.
        echo [*] Yerel sanal ortam olusturularak yukleniyor...
        "%PY_CMD%" -m venv .venv
        if exist ".venv\Scripts\python.exe" (
            set "PY_CMD=.venv\Scripts\python.exe"
            "%PY_CMD%" -m pip install --upgrade pip
            "%PY_CMD%" -m pip install -r requirements.txt
        )
    )
    echo [*] Kutuphaneler basariyla hazirlandi!
    echo.
)

:: 5. Supervisor ortam degiskeni
set BOT_SUPERVISED=1

echo [*] Python Yorumlayicisi: %PY_CMD%
echo [*] Fiyat Alarm Botu baslatiliyor...
echo [*] Kod veya ayar degisikliginde otomatik yeniden baslatilacaktir - Hot-Reload aktif.
echo [*] Durdurmak icin pencereyi kapatabilir veya Ctrl + C tuslarina basabilirsiniz.
echo.

:loop
"%PY_CMD%" main.py %*
set EXIT_CODE=%ERRORLEVEL%

if %EXIT_CODE% equ 42 (
    echo.
    echo ========================================================
    echo  [HOT-RELOAD] Kod veya yapilandirma degisikligi algilandi!
    echo  Bot ayni pencerede hemen yeniden baslatiliyor...
    echo ========================================================
    echo.
    goto loop
)

if %EXIT_CODE% equ 0 (
    echo.
    echo ========================================================
    echo Bot basariyla sonlandirildi.
    echo Pencereyi kapatmak icin herhangi bir tusa basin...
    echo ========================================================
    pause
    exit /b 0
)

echo.
echo ========================================================
echo [UYARI] Bot beklenmedik bir sekilde sonlandi - Hata Kodu: %EXIT_CODE%
echo 5 saniye icinde otomatik olarak yeniden baslatilacak...
echo Durdurmak icin pencereyi kapatin veya Ctrl + C tuslarina basin.
echo ========================================================
timeout /t 5 /nobreak >nul
goto loop
