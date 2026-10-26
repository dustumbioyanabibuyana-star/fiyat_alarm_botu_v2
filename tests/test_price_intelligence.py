"""
Tests for Price Intelligence: Price Glitch (Bug) Detector, All-Time Low (ATL) Badge,
and Cross-Store Matching in Fiyat Alarm Botu.
"""

import pytest
from unittest.mock import MagicMock

from database import Database
from notifier import TelegramNotifier


@pytest.fixture
def test_db(tmp_path):
    db_file = tmp_path / "test_intel.db"
    db = Database(str(db_file))
    db.init_db()
    return db


@pytest.fixture
def notifier():
    return TelegramNotifier(bot_token="test_token", chat_id="12345678")


class TestCrossStoreMatching:
    def test_find_cross_store_prices(self, test_db):
        # Insert same/similar model in multiple stores
        test_db.upsert_product(
            url="https://vatan.com/7800x3d",
            title="AMD Ryzen 7 7800X3D 4.2GHz Soket AM5",
            store="Vatan",
            normal_price=16500.0,
            category="İşlemci",
        )
        test_db.upsert_product(
            url="https://incehesap.com/7800x3d",
            title="AMD Ryzen 7 7800X3D Tray İşlemci",
            store="İncehesap",
            normal_price=16200.0,
            category="İşlemci",
        )
        test_db.upsert_product(
            url="https://itopya.com/7800x3d",
            title="AMD Ryzen 7 7800X3D Kutusuz Fanlı",
            store="İtopya",
            normal_price=16800.0,
            category="İşlemci",
        )

        matches = test_db.find_cross_store_prices(
            title="AMD Ryzen 7 7800X3D İşlemci",
            current_store="Vatan",
        )
        assert len(matches) >= 2
        stores = [m["store"] for m in matches]
        assert "İncehesap" in stores
        assert "İtopya" in stores
        assert "Vatan" not in stores  # Excluded current store


class TestPriceGlitchAndATLBadges:
    def test_price_glitch_alert_formatting(self, notifier):
        msg = notifier.format_price_drop_message(
            product={
                "title": "Zotac RTX 5080 16GB Trinity",
                "url": "https://vatan.com/gpu",
                "store": "Vatan",
                "category": "Ekran Kartı",
            },
            old_price=90000.0,
            new_price=35000.0,  # 61.1% drop, 55,000 TL saving -> GLITCH!
            is_lowest=True,
            is_glitch=True,
            is_all_time_low=True,
            cross_store_matches=[
                {"store": "İncehesap", "price": 89000.0},
                {"store": "İtopya", "price": 91500.0},
            ],
        )

        assert "OLASI FİYAT HATASI / ACİL KUPON İHTİMALİ" in msg
        assert "TÜM ZAMANLARIN EN DİP FİYATI (ATL)" in msg
        assert "Piyasa:" in msg
        assert "İncehesap: 89.000 TL" in msg

    def test_normal_deal_formatting(self, notifier):
        msg = notifier.format_price_drop_message(
            product={
                "title": "Normal Monitor",
                "url": "https://vatan.com/mon",
                "store": "Vatan",
                "category": "Monitör",
            },
            old_price=10000.0,
            new_price=8500.0,  # 15% drop -> normal deal, not glitch
            is_lowest=False,
            is_glitch=False,
            is_all_time_low=False,
            cross_store_matches=[],
        )

        assert "OLASI FİYAT HATASI" not in msg
        assert "TÜM ZAMANLARIN EN DİP FİYATI (ATL)" not in msg
        assert "Piyasa:" not in msg
