# Fiyat Alarm Botu - PowerShell Baslatici
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Fiyat Alarm Botu - Vatan / MediaMarkt / Amazon / Teknosa"

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "        FIYAT ALARM BOTU - POWERSHELL BASLATICI         " -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host ""

Set-Location -Path $PSScriptRoot

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "[HATA] Python bulunamadi! Lutfen Python'un kurulu oldugundan emin olun." -ForegroundColor Red
    Read-Host "Kapatmak icin Enter'a basin..."
    exit 1
}

Write-Host "[*] Fiyat Alarm Botu baslatiliyor..." -ForegroundColor Green
Write-Host "[*] Durdurmak icin Ctrl + C tuslarina basabilirsiniz." -ForegroundColor Yellow
Write-Host ""

python main.py $args
