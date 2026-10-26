import pytest
from notifier import TelegramNotifier
from discord_notifier import DiscordNotifier


def test_telegram_price_drop_with_coupon_badge():
    notifier = TelegramNotifier(bot_token="fake", chat_id="123")
    product = {
        "title": "AMD Ryzen 7 7800X3D İşlemci",
        "url": "https://www.hepsiburada.com/test-p-1",
        "store": "Hepsiburada",
        "category": "İşlemci",
        "coupon_discount": 1500.0,
        "coupon_description": "1.500 TL Satıcı Kuponu",
    }
    # Old price 16000, new price (effective) 14500
    msg = notifier.format_price_drop_message(
        product=product,
        old_price=16000.0,
        new_price=14500.0,
    )

    assert "🎟️" in msg
    assert "KUPON" in msg
    assert "1.500" in msg
    assert "1.500 TL Satıcı Kuponu" in msg


def test_discord_price_drop_with_coupon_embed():
    notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/fake")
    product = {
        "title": "MSI GeForce RTX 5080 Gaming OC",
        "url": "https://www.amazon.com.tr/dp/B0123456",
        "store": "Amazon",
        "category": "Ekran Kartı",
        "coupon_discount": 2000.0,
        "coupon_description": "2.000 TL Kupon",
    }
    embed = notifier.build_price_drop_embed(
        product=product,
        old_price=55000.0,
        new_price=53000.0,
    )

    # Check fields for coupon
    field_names = [f["name"] for f in embed.get("fields", [])]
    field_values = [f["value"] for f in embed.get("fields", [])]
    assert any("Kupon" in name or "Kupon" in val for name, val in zip(field_names, field_values))
