"""
Sessiz / Arka Plan Baslatici (CMD Penceresi Acilmaz)
Cift tiklandiginda hicbir siyah pencere acilmaz, arka planda pythonw.exe ile calisir.
Basladiginda Telegram'a 'Fiyat Alarm Botu Baslatildi' mesaji gonderir.
Loglari 'bot.log' dosyasina yazar.
Durdurmak icin: stop_bot.bat veya stop_bot.ps1 dosyasina tiklayin.
"""
import os
import sys
from pathlib import Path

# Calisma dizinini bu dosyanin bulundugu klasor yap
os.chdir(Path(__file__).resolve().parent)

from main import main

if __name__ == "__main__":
    main()
