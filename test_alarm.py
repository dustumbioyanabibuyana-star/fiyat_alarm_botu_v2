"""
Fiyat Alarmı Test Aracı.
Telegram bildirim sisteminin, fiyat düşüş alarmlarının ve butonların
kusursuz çalıştığını test etmek için örnek bildirimler gönderir.
"""

import sys
from pathlib import Path
import yaml

# Add current directory to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from notifier import TelegramNotifier


def main():
    print("========================================================")
    print("           FİYAT ALARMI - TEST ARACI                   ")
    print("========================================================")

    config_path = Path(__file__).resolve().parent / "config.yaml"
    if not config_path.exists():
        print("[HATA] config.yaml bulunamadı!")
        return

    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    telegram_cfg = config.get("telegram", {})
    bot_token = telegram_cfg.get("bot_token")
    chat_id = telegram_cfg.get("chat_id")

    if not bot_token or not chat_id:
        print("[HATA] config.yaml içinde bot_token veya chat_id eksik!")
        return

    notifier = TelegramNotifier(bot_token=bot_token, chat_id=chat_id)

    print("\n[*] Telegram'a örnek FİYAT DÜŞÜŞ ALARMI gönderiliyor...")

    sample_product = {
        "title": "[TEST BİLDİRİMİ] ASUS ROG Strix GeForce RTX 4080 SUPER 16GB OC",
        "url": "https://www.vatanbilgisayar.com",
        "store": "Vatan Bilgisayar",
        "category": "Ekran Kartı",
        "current_price": 39999.0,
        "campaign_name": "🌙 Geceye Özel İndirim",
    }

    ok = notifier.send_price_drop(
        product=sample_product,
        old_price=54999.0,
        new_price=39999.0,
        is_lowest=True,
    )

    if ok:
        print(" -> [BAŞARILI] Fiyat düşüş alarmı Telegram'a iletildi! (%27.3 İndirim / Sıcak Fırsat)")
    else:
        print(" -> [HATA] Fiyat düşüş alarmı gönderilemedi.")

    print("\n[*] Telegram'a örnek HEDEF TAVAN AVI ALARMI (Sniping) gönderiliyor...")

    target_product = {
        "title": "[TEST BİLDİRİMİ] MSI GeForce RTX 5090 SUPRIM LIQUID 32GB",
        "url": "https://www.amazon.com.tr",
        "store": "Amazon Türkiye",
        "category": "Ekran Kartı",
        "current_price": 189999.0,
    }

    target_rule = {
        "keyword": "5090",
        "max_price": 250000.0,
        "label": "RTX 5090 Avı",
    }

    ok2 = notifier.send_target_hit(product=target_product, target_rule=target_rule)

    if ok2:
        print(" -> [BAŞARILI] Hedef tavan avı alarmı Telegram'a iletildi! (Tavan: 250.000 TL / Fiyat: 189.999 TL)")
    else:
        print(" -> [HATA] Hedef alarmı gönderilemedi.")

    print("\n========================================================")
    print("Test tamamlandı. Telegram uygulamanızı kontrol edebilirsiniz!")
    print("========================================================")


if __name__ == "__main__":
    main()
