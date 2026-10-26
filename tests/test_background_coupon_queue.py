import pytest
from unittest.mock import MagicMock
from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


def test_pure_cpu_guard_in_target_alerts(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
telegram:
  bot_token: ""
  chat_id: ""
target_alerts:
  - keyword: "7800x3d"
    min_price: 5000
    max_price: 20000
    label: "7800X3D Avı"
categories: []
products: []
    """, encoding="utf-8")

    db_file = tmp_path / "test.db"
    engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))
    engine.notifier.send_target_hit = MagicMock()

    stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}

    # Case 1: Prebuilt system with 7800X3D -> Should NOT trigger target hit!
    prebuilt = ParsedProduct(
        url="https://example.com/prebuilt-7800x3d",
        title="ModArt V1 / Ryzen 7 7800X3D / RTX 5070 Hazır Sistem Gaming PC",
        normal_price=18000.0,
        is_in_stock=True,
    )
    engine._process_product(prebuilt, "Hazır Sistem", stats)
    assert engine.notifier.send_target_hit.call_count == 0

    # Case 2: Liquid cooler for 7800X3D -> Should NOT trigger target hit!
    cooler = ParsedProduct(
        url="https://example.com/cooler-7800x3d",
        title="Thermalright 7800X3D Uyumlu Sıvı Soğutucu Fan",
        normal_price=8000.0,
        is_in_stock=True,
    )
    engine._process_product(cooler, "Soğutucu", stats)
    assert engine.notifier.send_target_hit.call_count == 0

    # Case 3: Pure 7800X3D standalone CPU -> MUST trigger target hit!
    cpu = ParsedProduct(
        url="https://example.com/pure-7800x3d",
        title="AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz Tray İşlemci",
        normal_price=14000.0,
        is_in_stock=True,
    )
    engine._process_product(cpu, "İşlemci", stats)
    assert engine.notifier.send_target_hit.call_count == 1


def test_inspect_priority_coupons_discovers_coupon(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
telegram:
  bot_token: ""
  chat_id: ""
categories: []
products: []
    """, encoding="utf-8")

    db_file = tmp_path / "test.db"
    engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

    # Seed an item in DB with baseline 30.000 TL and no coupon
    engine.db.upsert_product(
        url="https://www.hepsiburada.com/asus-monitor-p-123",
        title="ASUS ROG 27 OLED Oyuncu Monitörü",
        store="Hepsiburada",
        normal_price=30000.0,
        category="Oyuncu Monitörü",
    )

    # Mock scraper's parse_product_page to return a live page with 3.000 TL coupon
    mock_scraper = MagicMock()
    mock_scraper.fetch_html.return_value = "<html>mock</html>"
    mock_scraper.parse_product_page.return_value = ParsedProduct(
        url="https://www.hepsiburada.com/asus-monitor-p-123",
        title="ASUS ROG 27 OLED Oyuncu Monitörü",
        normal_price=30000.0,
        coupon_discount=3000.0,
        coupon_description="Sepette 3.000 TL İndirim",
        is_in_stock=True,
    )
    engine.get_scraper_for_url = MagicMock(return_value=mock_scraper)

    # Run inspect_priority_coupons batch
    updated_count = engine.inspect_priority_coupons(batch_size=5)
    assert updated_count >= 1

    # Check that product in DB now has coupon_discount and current_price drops to 27000
    row = engine.db.get_product_by_url("https://www.hepsiburada.com/asus-monitor-p-123")
    assert row["coupon_discount"] == 3000.0
    assert row["current_price"] == 27000.0
