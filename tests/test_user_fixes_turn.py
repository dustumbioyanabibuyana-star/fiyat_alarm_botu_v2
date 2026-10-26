import pytest
import yaml
from main import PriceTrackerEngine
from database import Database
from notifier import TelegramNotifier
from scrapers.base import ParsedProduct


def test_is_priority_product_rejects_prebuilt_system_with_7800x3d(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
telegram:
  bot_token: ""
  chat_id: ""
priority_keywords:
  - "7800x3d"
  - "9800x3d"
target_alerts: []
categories: []
products: []
    """, encoding="utf-8")
    db_file = tmp_path / "test.db"
    engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

    # Prebuilt system with 7800X3D in title MUST NOT be VIP
    prebuilt_title = "Genesis Ultra | AMD Ryzen 7 7800X3D | 16 GB DDR5 | MSI RTX 5070 12 GB | 1 TB SSD OEM Paket"
    prebuilt_url = "https://www.incehesap.com/genesis-ultra-gaming-pc"
    assert engine.is_priority_product(prebuilt_title, prebuilt_url) is False

    # Standalone pure CPU MUST be VIP
    pure_cpu_title = "AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz Tray İşlemci"
    pure_cpu_url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
    assert engine.is_priority_product(pure_cpu_title, pure_cpu_url) is True


def test_no_peer_benchmark_for_prebuilt_systems(tmp_path):
    db_file = tmp_path / "test.db"
    db = Database(db_path=str(db_file))
    db.init_db()

    # Seed an Itopya prebuilt
    db.upsert_product(
        url="https://www.itopya.com/modart-v1-pc",
        title="ModArt V1 / AMD Ryzen 7 7800X3D / RTX 5070 / OEM Paket",
        store="İtopya",
        normal_price=75243.50,
        category="Hazır Sistem",
    )

    # Incehesap prebuilt product
    incehesap_title = "Genesis Ultra | AMD Ryzen 7 7800X3D | 16 GB DDR5 | MSI RTX 5070 12 GB | 1 TB SSD OEM Paket"
    matches = db.find_cross_store_prices(
        title=incehesap_title,
        current_store="İncehesap",
        category="Hazır Sistem",
    )

    # Must be EMPTY - prebuilt systems should NEVER cross-compare pricing
    assert matches == []


def test_notifier_consistent_urune_git_buttons():
    notifier = TelegramNotifier(bot_token="fake", chat_id="123")
    product = {
        "title": "AMD Ryzen 7 7800X3D İşlemci",
        "url": "https://www.vatanbilgisayar.com/7800x3d.html",
        "store": "Vatan",
        "category": "İşlemci",
    }

    # 1. Deal keyboard with product_id (2 rows)
    kb_with_id = notifier.create_deal_keyboard(product["url"], product_id=1)
    btn_text = kb_with_id["inline_keyboard"][1][0]["text"]
    assert "Ürüne Git" in btn_text
    assert "KOŞ" not in btn_text
    assert "HEMEN AL" not in btn_text
    assert "stok bitebilir" not in btn_text.lower()

    # 2. Deal keyboard without product_id (1 row)
    kb_without_id = notifier.create_deal_keyboard(product["url"])
    btn_text2 = kb_without_id["inline_keyboard"][0][0]["text"]
    assert "Ürüne Git" in btn_text2
    assert "KOŞ" not in btn_text2

    # 3. Message text must not contain panicky 'HEMEN AL'
    msg = notifier.format_price_drop_message(
        product=product,
        old_price=17000.0,
        new_price=15000.0,
        is_glitch=True,
    )
    assert "HEMEN AL" not in msg
    assert "SANİYELER İÇİNDE BİTEBİLİR" not in msg


def test_target_alert_prices_in_config():
    from pathlib import Path
    cfg_file = Path(__file__).resolve().parent.parent / "config.yaml"
    with open(cfg_file, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    alerts = {r["keyword"]: r for r in cfg.get("target_alerts", [])}
    assert "7800x3d" in alerts
    assert "9800x3d" in alerts
    assert alerts["7800x3d"]["max_price"] == 15750
    assert alerts["9800x3d"]["max_price"] == 22000
