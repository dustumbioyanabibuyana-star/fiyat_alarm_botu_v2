import pytest
from unittest.mock import MagicMock, patch
from fiyat_alarm_botu.database import Database
from fiyat_alarm_botu.notifier import TelegramNotifier
from fiyat_alarm_botu.main import PriceTrackerEngine


class TestDynamicCatalogAndStores:
    """Verifies dynamic store discovery, catalog update notifications, and database helpers."""

    def test_database_store_and_category_helpers(self, tmp_path):
        db_file = str(tmp_path / "test_catalog.db")
        db = Database(db_file)
        db.init_db()

        # Seed products across multiple stores and categories
        db.upsert_product(
            url="https://www.hepsiburada.com/item-1",
            title="Hepsiburada Monitör",
            store="Hepsiburada",
            category="Monitör",
            normal_price=10000.0,
            is_in_stock=True,
        )
        db.upsert_product(
            url="https://www.amazon.com.tr/item-2",
            title="Amazon GPU",
            store="Amazon",
            category="Ekran Kartı",
            normal_price=25000.0,
            is_in_stock=True,
        )
        db.upsert_product(
            url="https://www.vatanbilgisayar.com/item-3",
            title="Vatan Monitör",
            store="Vatan",
            category="Monitör",
            normal_price=12000.0,
            is_in_stock=True,
        )

        stores = db.get_all_stores()
        assert "Amazon" in stores
        assert "Hepsiburada" in stores
        assert "Vatan" in stores

        cat_counts = db.get_category_counts()
        assert cat_counts["Monitör"] == 2
        assert cat_counts["Ekran Kartı"] == 1

    def test_send_catalog_update(self):
        notifier = TelegramNotifier(bot_token="fake:token", chat_id="123456")
        with patch.object(notifier.session, "post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"ok": True}
            mock_post.return_value = mock_resp

            success = notifier.send_catalog_update(
                new_count=1386,
                total_count=4325,
                stores=["Amazon", "Hepsiburada", "Vatan"],
                category_breakdown={"Monitör": 1210, "Ekran Kartı": 176},
            )
            assert success is True
            payload = mock_post.call_args[1]["json"]
            text = payload["text"]
            assert "KATALOG GÜNCELLENDİ" in text
            assert "+1,386 Ürün" in text
            assert "4,325 Ürün" in text
            assert "Hepsiburada" in text
            assert "Monitör: 1210 ürün" in text

    def test_engine_dynamic_store_discovery(self, tmp_path):
        db_file = str(tmp_path / "test_engine_stores.db")
        db = Database(db_file)
        db.init_db()

        # Engine with custom categories including Hepsiburada
        cfg_file = str(tmp_path / "test_config.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("""
telegram:
  bot_token: "fake:token"
  chat_id: "123456"
settings:
  notify_on_catalog_update: true
categories:
  - name: "Hepsiburada RTX 50"
    url: "https://www.hepsiburada.com/ekran-kartlari-c-204"
products:
  - url: "https://www.itopya.com/test-product"
""")

        engine = PriceTrackerEngine(
            config_path=cfg_file,
            db=db,
            scraper=MagicMock(),
            notifier=MagicMock(),
        )

        stores = engine._get_configured_and_active_stores()
        assert "Hepsiburada" in stores
        assert "İtopya" in stores
