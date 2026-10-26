import pytest
from main import PriceTrackerEngine


def test_one_tl_drop_on_vip_pure_cpu(tmp_path):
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
products:
  - url: "https://www.hepsiburada.com/amd-ryzen-7-9800x3d-4-7-ghz-96-mb-cache-am5-islemci-pm-HBC00007GWW1Y"
    category: "İşlemci"
    vip: true
    min_drop_tl: 1.0
  - url: "https://www.hepsiburada.com/amd-ryzen-7-7800x3d-4-2-ghz-96-mb-cache-am5-islemci-pm-HBC000054T5U1"
    category: "İşlemci"
    vip: true
    min_drop_tl: 1.0
    """, encoding="utf-8")
    db_file = tmp_path / "test.db"
    engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

    # Test 1: 9800X3D drops by exactly 1 TL (from 23,681.73 to 23,680.73)
    is_qualified, is_vip = engine.is_qualified_discount(
        title="AMD Ryzen 7 9800X3D 4,7 GHz 96 MB Cache AM5 İşlemci",
        url="https://www.hepsiburada.com/amd-ryzen-7-9800x3d-4-7-ghz-96-mb-cache-am5-islemci-pm-HBC00007GWW1Y",
        old_price=23681.73,
        new_price=23680.73,
    )
    assert is_qualified is True
    assert is_vip is True

    # Test 2: 7800X3D drops by exactly 1 TL (from 16,266.85 to 16,265.85)
    is_qualified2, is_vip2 = engine.is_qualified_discount(
        title="AMD Ryzen 7 7800X3D 4,2 GHz 96 MB Cache AM5 İşlemci",
        url="https://www.hepsiburada.com/amd-ryzen-7-7800x3d-4-2-ghz-96-mb-cache-am5-islemci-pm-HBC000054T5U1",
        old_price=16266.85,
        new_price=16265.85,
    )
    assert is_qualified2 is True
    assert is_vip2 is True

    # Test 3: Standalone 7800X3D discovered from category (not explicitly in products list) also qualifies on 1 TL drop
    is_qualified3, is_vip3 = engine.is_qualified_discount(
        title="AMD Ryzen 7 7800X3D AM5 Tray İşlemci",
        url="https://www.vatanbilgisayar.com/amd-7800x3d-tray.html",
        old_price=15800.0,
        new_price=15799.0,
    )
    assert is_qualified3 is True
    assert is_vip3 is True

    # Test 4: Prebuilt system with 7800X3D dropping 1 TL MUST NOT qualify (no spam)
    is_qualified4, is_vip4 = engine.is_qualified_discount(
        title="Genesis Ultra | AMD Ryzen 7 7800X3D | 16 GB DDR5 | RTX 5070 OEM Paket",
        url="https://www.incehesap.com/genesis-ultra-gaming-pc",
        old_price=130809.0,
        new_price=130808.0,
    )
    assert is_qualified4 is False
