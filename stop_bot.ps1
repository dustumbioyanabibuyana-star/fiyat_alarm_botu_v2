# Fiyat Alarm Botu - PowerShell Durdurucu
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "         FIYAT ALARM BOTU - DURDURUCU                   " -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host ""

$stopped = 0
Get-Process -Name python, pythonw -ErrorAction SilentlyContinue | ForEach-Object {
    try {
        $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)" -ErrorAction SilentlyContinue).CommandLine
        if ($cmd -match "main.py" -or $cmd -match "run_silent.pyw") {
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
            $stopped++
        }
    } catch {}
}

if ($stopped -gt 0) {
    Write-Host "[OK] $stopped adet Fiyat Alarm Botu sureci basariyla durduruldu." -ForegroundColor Green
} else {
    Write-Host "[BILGI] Calisan bot sureci bulunamadi." -ForegroundColor Yellow
}

Write-Host ""
Start-Sleep -Seconds 2
