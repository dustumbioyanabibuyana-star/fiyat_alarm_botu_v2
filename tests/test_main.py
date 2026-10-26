"""
Unit tests for PriceTrackerEngine and main module in Fiyat Alarm Botu.
"""

from unittest.mock import MagicMock, patch
import pytest
import yaml

from fiyat_alarm_botu.database import Database
from fiyat_alarm_botu.main import PriceTrackerEngine, parse_args, ConsoleDashboard
from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def temp_config_file(tmp_path):
    """Creates a temporary config YAML file for testing."""
    config_data = {
        "telegram": {
            "bot_token": "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            "chat_id": "987654321",
        },
        "settings": {
            "interval_seconds": 60,
            "min_discount_tl": 100.0,
            "min_discount_percent": 1.0,
            "request_timeout_seconds": 5,
            "jitter_min_seconds": 0.1,
            "jitter_max_seconds": 0.2,
        },
        "categories": [
            {
                "url": "https://www.vatanbilgisayar.com/oyuncu-monitoru/",
                "category": "Oyuncu Monitörü",
            }
        ],
        "products": [
            {
                "url": "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html",
                "category": "İşlemci",
            }
        ],
    }
    cfg_file = tmp_path / "test_config.yaml"
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f)
    return str(cfg_file)


@pytest.fixture
def temp_db(tmp_path):
    """Returns an initialized temporary database file."""
    db_path = str(tmp_path / "test_tracker.db")
    db = Database(db_path)
    db.init_db()
    return db


class TestPriceTrackerEngineInit:
    """Tests engine initialization, config loading, and baseline flag determination."""

    def test_engine_init_with_empty_db_sets_baseline_true(self, temp_config_file, tmp_path):
        db_path = str(tmp_path / "empty.db")
        engine = PriceTrackerEngine(config_path=temp_config_file, db_path=db_path)

        assert engine.is_baseline_run is True
        assert engine.interval_seconds == 60
        assert engine.min_discount_tl == 100.0
        assert engine.min_discount_percent == 1.0
        assert engine.jitter_min == 0.1
        assert engine.jitter_max == 0.2
        assert len(engine.categories) == 1
        assert len(engine.products) == 1
        assert engine.notifier.is_configured() is True

    def test_engine_init_with_existing_products_sets_baseline_false(self, temp_config_file, temp_db):
        temp_db.upsert_product(
            url="https://www.vatanbilgisayar.com/p1.html",
            title="Existing Product",
            store="Vatan Bilgisayar",
            normal_price=1000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Test",
        )
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        assert engine.is_baseline_run is False

    def test_engine_init_missing_config_uses_safe_defaults(self, tmp_path):
        non_existent_config = str(tmp_path / "does_not_exist.yaml")
        db_path = str(tmp_path / "fallback.db")
        engine = PriceTrackerEngine(config_path=non_existent_config, db_path=db_path)

        assert engine.interval_seconds == 300
        assert engine.min_discount_tl == 100.0
        assert engine.min_discount_percent == 1.0
        assert engine.notify_on_new_product is False
        assert engine.categories == []
        assert engine.products == []


class TestBaselineSeeding:
    """Tests baseline seeding logic on initial run (no Telegram spam)."""

    def test_baseline_run_saves_products_and_skips_telegram(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        assert engine.is_baseline_run is True

        # Mock scraper category and product fetch
        sample_category_products = [
            ParsedProduct(
                url="https://www.vatanbilgisayar.com/monitor1.html",
                title="Monitor 1",
                normal_price=5000.0,
                campaign_price=None,
                campaign_name=None,
                is_in_stock=True,
            ),
            ParsedProduct(
                url="https://www.vatanbilgisayar.com/monitor2.html",
                title="Monitor 2",
                normal_price=8000.0,
                campaign_price=7500.0,
                campaign_name="Gece İndirimi",
                is_in_stock=True,
            ),
        ]
        sample_direct_product = ParsedProduct(
            url="https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html",
            title="AMD Ryzen 7 7800X3D",
            normal_price=15000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=sample_category_products), \
             patch.object(engine.scraper, "parse_product_page", return_value=sample_direct_product), \
             patch.object(engine.notifier, "send_new_product") as mock_send_new, \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            # Telegram alerts should be completely suppressed on baseline run
            mock_send_new.assert_not_called()
            mock_send_drop.assert_not_called()

            # Baseline run should now be toggled to False
            assert engine.is_baseline_run is False

            # Products must be saved in database
            all_prods = engine.db.get_all_products()
            assert len(all_prods) == 3

            # Stats verification
            assert stats["scanned_categories"] == 1
            assert stats["scanned_products"] == 3
            assert stats["new_products"] == 3
            assert stats["price_drops"] == 0
            assert stats["restocks"] == 0
            assert stats["errors"] == 0


class TestSubsequentCycleNotifications:
    """Tests price drop, new product discovery, and restock notifications after baseline."""

    def test_new_product_saved_to_db_and_skips_notification_by_default(self, temp_config_file, temp_db):
        """By default notify_on_new_product is False: new items are saved in DB but skip Telegram."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False  # Mark baseline as already done
        assert engine.notify_on_new_product is False

        new_item = ParsedProduct(
            url="https://www.vatanbilgisayar.com/monitor-yeni.html",
            title="Yeni Çıkan Monitör",
            normal_price=9500.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=[new_item]), \
             patch.object(engine.scraper, "parse_product_page", return_value=None), \
             patch.object(engine.notifier, "send_new_product") as mock_send_new, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            mock_send_new.assert_not_called()
            assert stats["new_products"] == 1
            # Product should be in database
            saved = engine.db.get_product_by_url(new_item.url)
            assert saved is not None
            assert saved["title"] == "Yeni Çıkan Monitör"

    def test_new_product_triggers_notification_when_enabled(self, temp_config_file, temp_db):
        """When notify_on_new_product is set to True, new product alerts are sent."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.notify_on_new_product = True

        new_item = ParsedProduct(
            url="https://www.vatanbilgisayar.com/monitor-yeni-2.html",
            title="Yeni Çıkan Monitör 2",
            normal_price=12000.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=[new_item]), \
             patch.object(engine.scraper, "parse_product_page", return_value=None), \
             patch.object(engine.notifier, "send_new_product", return_value=True) as mock_send_new, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            mock_send_new.assert_called_once()
            called_product = mock_send_new.call_args[0][0]
            assert called_product["title"] == "Yeni Çıkan Monitör 2"
            assert stats["new_products"] == 1

    def test_price_drop_triggers_notification_when_thresholds_met(self, temp_config_file, temp_db):
        # Pre-seed product in database
        url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            store="Vatan Bilgisayar",
            normal_price=16000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="İşlemci",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []  # Only run direct product check

        # Dropped price: 16,000 -> 14,500 TL (Drop: 1,500 TL, 9.375% -> exceeds 100 TL & 1.0%)
        dropped_product = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            normal_price=14500.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped_product), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            mock_send_drop.assert_called_once()
            args, kwargs = mock_send_drop.call_args
            assert args[0]["url"] == url
            assert kwargs["old_price"] == 16000.0
            assert kwargs["new_price"] == 14500.0
            assert kwargs["is_lowest"] is True
            assert stats["price_drops"] == 1

    def test_price_drop_below_threshold_does_not_trigger_notification(self, temp_config_file, temp_db):
        url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            store="Vatan Bilgisayar",
            normal_price=16000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="İşlemci",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []

        # Drop: 16,000 -> 15,950 TL (50 TL drop < 100 TL threshold, 0.31% < 1.0%)
        small_drop_product = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            normal_price=15950.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=small_drop_product), \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0
            # Database should still be updated with latest price
            saved = engine.db.get_product_by_url(url)
            assert saved["current_price"] == 15950.0

    def test_price_drop_aborted_when_live_product_page_shows_higher_price(self, temp_config_file, temp_db):
        """
        Anti-Phantom Drop Gate:
        Category card claims price dropped (110.819 -> 101.499 TL),
        but live product detail page is still at 110.819 TL (or higher).
        The bot must detect the stale/fake drop, abort notification, and keep DB updated to live price.
        """
        url = "https://www.incehesap.com/apex-quantum-oem-paket-fiyati-76200/"
        temp_db.upsert_product(
            url=url,
            title="Apex Quantum",
            store="İncehesap",
            normal_price=110819.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Hazır Sistem",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []

        # Category card says 101.499 TL (looks like 9.320 TL drop)
        stale_card = ParsedProduct(
            url=url,
            title="Apex Quantum",
            normal_price=101499.0,
            is_in_stock=True,
        )

        # But live product page says 110.819 TL!
        live_page = ParsedProduct(
            url=url,
            title="Apex Quantum",
            normal_price=110819.0,
            is_in_stock=True,
        )

        stats = {"scanned_categories": 0, "scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.incehesap_scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.incehesap_scraper, "parse_product_page", return_value=live_page), \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop:

            engine._process_product(stale_card, category="Hazır Sistem", stats=stats)

            # Notification must NOT be sent
            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0
            # Database must reflect live product page price
            saved = engine.db.get_product_by_url(url)
            assert saved["current_price"] == 110819.0

    def test_price_drop_aborted_when_live_product_page_is_out_of_stock(self, temp_config_file, temp_db):
        """
        Anti-Ghost Stock Gate:
        Category card claims price dropped and in stock,
        but live product detail page is actually out of stock (Tükendi).
        The bot must detect the out-of-stock condition, abort notification, and mark DB as out of stock.
        """
        url = "https://www.incehesap.com/apex-quantum-oem-paket-fiyati-76200/"
        temp_db.upsert_product(
            url=url,
            title="Apex Quantum",
            store="İncehesap",
            normal_price=110819.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Hazır Sistem",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []

        # Category card says 99.499 TL and in-stock
        stale_card = ParsedProduct(
            url=url,
            title="Apex Quantum",
            normal_price=99499.0,
            is_in_stock=True,
        )

        # But live product page says OUT OF STOCK!
        live_oos_page = ParsedProduct(
            url=url,
            title="Apex Quantum",
            normal_price=99499.0,
            is_in_stock=False,
        )

        stats = {"scanned_categories": 0, "scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine.incehesap_scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.incehesap_scraper, "parse_product_page", return_value=live_oos_page), \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop:

            engine._process_product(stale_card, category="Hazır Sistem", stats=stats)

            # Notification must NOT be sent
            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0
            # Database must reflect out-of-stock status
            saved = engine.db.get_product_by_url(url)
            assert saved["is_in_stock"] == 0

    def test_cycle_deduplication_prevents_duplicate_processing_in_same_cycle(self, temp_config_file, temp_db):
        """
        Cycle Deduplication Invariant:
        If a product is already processed in the current scan cycle, a second sighting
        of the same URL in the same cycle (e.g. from duplicate category page or carousel)
        must be completely ignored to prevent within-cycle price flip-flop.
        """
        url = "https://www.incehesap.com/apex-quantum-oem-paket-fiyati-76200/"
        temp_db.upsert_product(
            url=url,
            title="Apex Quantum",
            store="İncehesap",
            normal_price=110819.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Hazır Sistem",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        stats = {"scanned_categories": 0, "scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        first_prod = ParsedProduct(url=url, title="Apex Quantum", normal_price=110819.0, is_in_stock=True)
        second_prod = ParsedProduct(url=url, title="Apex Quantum", normal_price=101499.0, is_in_stock=True)

        with patch.object(engine.notifier, "send_price_drop") as mock_send_drop:
            # First sighting in cycle
            engine._process_product(first_prod, category="Hazır Sistem", stats=stats)
            # Second sighting in same cycle
            engine._process_product(second_prod, category="Hazır Sistem", stats=stats)

            # Must not trigger price drop on second sighting in same cycle
            mock_send_drop.assert_not_called()
            saved = engine.db.get_product_by_url(url)
            assert saved["current_price"] == 110819.0

    def test_high_ticket_low_percentage_drop_is_filtered_as_noise(self, temp_config_file, temp_db):
        """Tests that low-percentage drops on expensive high-ticket items (>= 30k TL) are filtered as noise."""
        url = "https://www.vatanbilgisayar.com/laptop-pro.html"
        temp_db.upsert_product(
            url=url,
            title="Pahalı Laptop",
            store="Vatan Bilgisayar",
            normal_price=100000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Laptop",
        )
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.min_discount_tl = 1000.0
        engine.min_discount_percent = 5.0
        engine.categories = []

        # Drop: 100,000 -> 98,500 (1,500 TL drop, but only 1.5% < 5%) -> High-ticket anti-noise filter blocks it
        dropped = ParsedProduct(url=url, title="Pahalı Laptop", normal_price=98500.0, is_in_stock=True)

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0

    def test_accessory_cable_does_not_pollute_db_or_trigger_target_alert(self, temp_config_file, temp_db):
        """Tests that accessories like 12VHPWR cables are rejected from GPU category and target alerts."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        engine.categories = []

        cable_url = "https://www.amazon.com.tr/dp/B0F9XWVYD7"
        cable = ParsedProduct(
            url=cable_url,
            title="AsiaHorse Hydrus 12VHPWR Modüler Kablo 12+4 Pin RTX 4090/4080/5080/5070",
            normal_price=1599.0,
            is_in_stock=True,
        )

        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(cable, category="Ekran Kartı", stats=stats)

            mock_send_target.assert_not_called()
            # Cable should NOT be saved in DB
            saved = temp_db.get_product_by_url(cable_url)
            assert saved is None

    def test_target_alert_respects_min_price_floor(self, temp_config_file, temp_db):
        """Tests that min_price prevents sub-floor anomaly hits."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        gpu_cheap = ParsedProduct(
            url="https://www.amazon.com.tr/dp/B0TESTCHEAP",
            title="GeForce RTX 5080 16GB Ekran Kartı",
            normal_price=1500.0,  # Below min_price floor (25,000 TL)
            is_in_stock=True,
        )
        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(gpu_cheap, category="Ekran Kartı", stats=stats)
            mock_send_target.assert_not_called()

    def test_genuine_gpu_triggers_target_alert(self, temp_config_file, temp_db):
        """Tests that a genuine RTX 5080 within [min_price, max_price] triggers target alert."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        real_gpu = ParsedProduct(
            url="https://www.amazon.com.tr/dp/B0REAL5080",
            title="PNY GeForce RTX 5080 16GB GDDR7 Gaming Ekran Kartı",
            normal_price=89000.0,
            is_in_stock=True,
        )
        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(real_gpu, category="Ekran Kartı", stats=stats)
            mock_send_target.assert_called_once()

    def test_high_ticket_qualified_drop_triggers_notification(self, temp_config_file, temp_db):
        """Tests that genuine discounts on expensive items (>= 5% and >= 1500 TL) trigger notifications."""
        url = "https://www.vatanbilgisayar.com/laptop-pro.html"
        temp_db.upsert_product(
            url=url,
            title="Pahalı Laptop",
            store="Vatan Bilgisayar",
            normal_price=100000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="Laptop",
        )
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.min_discount_tl = 1000.0
        engine.min_discount_percent = 5.0
        engine.categories = []

        # Drop: 100,000 -> 94,000 (6,000 TL drop, 6.0% >= 5% and 6,000 >= 1500 TL) -> Triggers!
        dropped = ParsedProduct(url=url, title="Pahalı Laptop", normal_price=94000.0, is_in_stock=True)

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_called_once()
            assert stats["price_drops"] == 1

    def test_price_drop_triggers_when_only_percent_threshold_met(self, temp_config_file, temp_db):
        """Tests that when price drop % >= min_discount_percent even if TL < min_discount_tl, notification triggers."""
        url = "https://www.vatanbilgisayar.com/ram-ddr5.html"
        temp_db.upsert_product(
            url=url,
            title="DDR5 RAM",
            store="Vatan Bilgisayar",
            normal_price=3000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="RAM",
        )
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.min_discount_tl = 1000.0
        engine.min_discount_percent = 5.0
        engine.categories = []

        # Drop: 3,000 -> 2,700 (300 TL drop < 1000 TL, but 10.0% >= 5%) -> OR logic must trigger
        dropped = ParsedProduct(url=url, title="DDR5 RAM", normal_price=2700.0, is_in_stock=True)

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_called_once()
            assert stats["price_drops"] == 1

    def test_restock_triggers_notification(self, temp_config_file, temp_db):
        url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
        # Seed as out-of-stock
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            store="Vatan Bilgisayar",
            normal_price=15000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=False,
            category="İşlemci",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []
        engine.products = [{"url": url, "category": "İşlemci", "notify_restock": True}]

        # Product is now in stock at the same price
        restocked_product = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            normal_price=15000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=restocked_product), \
             patch.object(engine.notifier, "send_restock", return_value=True) as mock_send_restock, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            mock_send_restock.assert_called_once()
            called_product = mock_send_restock.call_args[0][0]
            assert called_product["url"] == url
            assert stats["restocks"] == 1

    def test_restock_skipped_when_notify_restock_false(self, temp_config_file, temp_db):
        """When notify_restock is False on a product, restock notification is suppressed."""
        url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            store="Vatan Bilgisayar",
            normal_price=15000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=False,
            category="İşlemci",
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.categories = []
        engine.products = [{"url": url, "category": "İşlemci", "notify_restock": False}]

        restocked_product = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 7800X3D",
            normal_price=15000.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=restocked_product), \
             patch.object(engine.notifier, "send_restock") as mock_send_restock, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_restock.assert_not_called()
            assert stats["restocks"] == 0


class TestResilienceAndScheduler:
    """Tests network error handling, jitter delay, and run_forever scheduler."""

    def test_network_error_on_one_category_continues_cycle(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.categories = [
            {"url": "https://www.vatanbilgisayar.com/failing-cat/", "category": "Fail"},
            {"url": "https://www.vatanbilgisayar.com/good-cat/", "category": "Good"},
        ]
        engine.products = []

        good_product = ParsedProduct(
            url="https://www.vatanbilgisayar.com/good-item.html",
            title="Good Item",
            normal_price=1200.0,
            is_in_stock=True,
        )

        def mock_fetch(url, **kwargs):
            if "failing" in url:
                raise ConnectionError("Network timeout")
            return "<html>good</html>"

        with patch.object(engine.scraper, "fetch_html", side_effect=mock_fetch), \
             patch.object(engine.scraper, "parse_category_page", return_value=[good_product]), \
             patch("time.sleep"):

            stats = engine.run_cycle()

            assert stats["scanned_categories"] == 1
            assert stats["errors"] == 1
            assert stats["scanned_products"] == 1
            assert len(engine.db.get_all_products()) == 1

    def test_jitter_applied_between_requests(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.categories = [
            {"url": "https://www.vatanbilgisayar.com/cat1/", "category": "C1"},
            {"url": "https://www.vatanbilgisayar.com/cat2/", "category": "C2"},
        ]
        engine.products = []

        with patch.object(engine.scraper, "fetch_html", return_value="<html></html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=[]), \
             patch("random.uniform", return_value=0.15) as mock_random, \
             patch("time.sleep") as mock_sleep:

            engine.run_cycle()

            # Jitter called for requests
            assert mock_random.call_count == 2
            mock_random.assert_called_with(engine.jitter_min, engine.jitter_max)
            mock_sleep.assert_called_with(0.15)

    def test_run_forever_stops_at_max_cycles(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)

        cycle_count = 0
        def fake_run_cycle():
            nonlocal cycle_count
            cycle_count += 1
            return {"scanned_categories": 1, "scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}

        with patch.object(engine, "run_cycle", side_effect=fake_run_cycle), \
             patch.object(engine.notifier, "send_startup_alert"), \
             patch("time.sleep") as mock_sleep:

            engine.run_forever(max_cycles=3)

            assert cycle_count == 3
            # Between cycle 1 and 2, and between cycle 2 and 3, sleep is called with interval_seconds
            assert mock_sleep.call_count == 2
            mock_sleep.assert_called_with(engine.interval_seconds)

    def test_run_forever_handles_keyboard_interrupt(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)

        with patch.object(engine, "run_cycle", side_effect=KeyboardInterrupt):
            # Should exit cleanly without raising KeyboardInterrupt
            engine.run_forever()


class TestCliArgs:
    """Tests CLI argument parsing."""

    def test_parse_args_defaults(self):
        args = parse_args([])
        assert args.single_run is False
        assert args.config == "fiyat_alarm_botu/config.yaml"
        assert args.db is None

    def test_parse_args_custom(self):
        args = parse_args(["--single-run", "--config", "custom.yaml", "--db", "custom.db"])
        assert args.single_run is True
        assert args.config == "custom.yaml"
        assert args.db == "custom.db"


class TestColoredConsoleFormatter:
    """Tests colored log formatter styling and highlights."""

    def test_price_drop_highlighted_in_bold_green(self):
        import logging
        from fiyat_alarm_botu.main import ColoredConsoleFormatter

        formatter = ColoredConsoleFormatter(use_color=True)
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="main.py",
            lineno=10,
            msg="[FİYAT DÜŞTÜ] ASUS RTX 5070 Ti: 45.000 TL -> 39.999 TL (-5.001 TL)",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        # Must contain ANSI bright green \033[92m and bold \033[1m
        assert "\033[92m" in formatted
        assert "\033[1m" in formatted
        assert ">>> [FİYAT DÜŞTÜ]" in formatted

    def test_store_tags_highlighted(self):
        import logging
        from fiyat_alarm_botu.main import ColoredConsoleFormatter

        formatter = ColoredConsoleFormatter(use_color=True)
        for tag, expected_color in [
            ("[Vatan]", "\033[96m"),
            ("[Amazon]", "\033[93m"),
            ("[MediaMarkt]", "\033[91m"),
            ("[Teknosa]", "\033[95m"),
        ]:
            record = logging.LogRecord(
                name="test",
                level=logging.INFO,
                pathname="main.py",
                lineno=10,
                msg=f"{tag} Kategori taranıyor...",
                args=(),
                exc_info=None,
            )
            formatted = formatter.format(record)
            assert expected_color in formatted, f"Color {expected_color} missing for {tag}"

    def test_uncolored_when_color_disabled(self):
        import logging
        from fiyat_alarm_botu.main import ColoredConsoleFormatter

        formatter = ColoredConsoleFormatter(use_color=False)
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="main.py",
            lineno=10,
            msg="[FİYAT DÜŞTÜ] Test Product: 1000 TL -> 800 TL",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        assert "\033[" not in formatted
        assert "[INFO]" in formatted
        assert "[FİYAT DÜŞTÜ]" in formatted


class TestConsoleDashboard:
    """Tests live single-line progress dashboard."""

    def test_dashboard_interactive_and_non_interactive(self):
        from fiyat_alarm_botu.main import ConsoleDashboard

        d_non = ConsoleDashboard(is_interactive=False)
        assert d_non.is_interactive is False

        d_inter = ConsoleDashboard(is_interactive=True)
        assert d_inter.is_interactive is True

    def test_update_progress_and_clear(self, capsys):
        from fiyat_alarm_botu.main import ConsoleDashboard

        d = ConsoleDashboard(is_interactive=True)
        d.update_progress("Amazon", "Oyuncu Monitörü", 15, 30, 630)
        out = capsys.readouterr().out
        assert "Amazon" in out
        assert "%50" in out
        assert "Oyuncu Monitörü" in out

        d.clear_progress()
        out_cleared = capsys.readouterr().out
        assert "\r" in out_cleared

    def test_log_price_drop_and_restock(self, capsys):
        from fiyat_alarm_botu.main import ConsoleDashboard

        d = ConsoleDashboard(is_interactive=True)
        d.log_price_drop(
            title="MSI RTX 5080",
            store="Vatan Bilgisayar",
            old_price=60000.0,
            new_price=52000.0,
            saving=8000.0,
            pct=13.3,
            url="https://vatanbilgisayar.com/msi-rtx-5080.html",
        )
        out = capsys.readouterr().out
        assert "MSI RTX 5080" in out
        assert "52,000.00 TL" in out
        assert "%13.3" in out

        d.log_restock(
            title="AMD Ryzen 7 7800X3D",
            store="Amazon",
            price=18500.0,
            url="https://amazon.com.tr/dp/...",
        )
        out_restock = capsys.readouterr().out
        assert "AMD Ryzen 7 7800X3D" in out_restock
        assert "18,500.00 TL" in out_restock

    def test_countdown_non_interactive(self):
        from unittest.mock import patch
        from fiyat_alarm_botu.main import ConsoleDashboard

        d = ConsoleDashboard(is_interactive=False)
        with patch("time.sleep") as mock_sleep:
            d.countdown(5)
            mock_sleep.assert_called_once_with(5)


class TestHybridPeerAndTargetAlerts:
    """Tests for peer benchmark glitch detection and user-defined target sniping alerts."""

    def test_peer_glitch_detected_on_new_product_and_alerts_as_price_drop(self, temp_config_file, temp_db):
        """
        When a new product (e.g. RTX 5090 at 200k TL) is discovered with zero price history,
        the bot benchmarks it against existing RTX 5090s in DB (at 400k TL) and triggers
        an immediate Tier 3 Fiyat Hatası price drop notification.
        """
        # Pre-seed an existing RTX 5090 in DB at 400.000 TL
        temp_db.upsert_product(
            url="https://www.vatanbilgisayar.com/rtx-5090-asus.html",
            title="ASUS ROG Strix GeForce RTX 5090 32GB",
            store="Vatan Bilgisayar",
            normal_price=400000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
        )

        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False  # Normal monitoring mode

        # New RTX 5090 listing appears at 200.000 TL (50% below peer benchmark)
        new_glitch_5090 = ParsedProduct(
            url="https://www.vatanbilgisayar.com/rtx-5090-msi-glitch.html",
            title="MSI GeForce RTX 5090 Gaming X 32GB",
            normal_price=200000.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=[new_glitch_5090]), \
             patch.object(engine.scraper, "parse_product_page", return_value=None), \
             patch.object(engine.notifier, "send_price_drop") as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()

            # send_price_drop should be triggered with old_price=400000.0, new_price=200000.0
            mock_send_drop.assert_called_once()
            call_kwargs = mock_send_drop.call_args[1]
            assert call_kwargs["old_price"] == 400000.0
            assert call_kwargs["new_price"] == 200000.0
            assert call_kwargs["is_lowest"] is True
            assert stats["price_drops"] == 1

    def test_target_alert_hit_triggers_instant_notification(self, temp_config_file, temp_db):
        """
        When a product matches a target rule (e.g. 5090 <= 250.000 TL),
        send_target_hit is called immediately.
        """
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5090", "max_price": 250000.0, "label": "RTX 5090 Avı"}
        ]

        product_5090 = ParsedProduct(
            url="https://www.vatanbilgisayar.com/rtx-5090-deal.html",
            title="MSI GeForce RTX 5090 Ventus 32GB",
            normal_price=210000.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_category_page", return_value=[product_5090]), \
             patch.object(engine.scraper, "parse_product_page", return_value=None), \
             patch.object(engine.notifier, "send_target_hit") as mock_send_target, \
             patch("time.sleep"):

            engine.run_cycle()

            mock_send_target.assert_called_once()
            rule_passed = mock_send_target.call_args[0][1]
            assert rule_passed["keyword"] == "5090"
            assert rule_passed["max_price"] == 250000.0

    def test_get_next_interval_dynamic_jitter(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        # Without jitter range (default 0)
        assert engine.get_next_interval() == engine.interval_seconds

        # With dynamic jitter range
        engine.interval_seconds = 180
        engine.interval_jitter_range = 30
        results = [engine.get_next_interval() for _ in range(50)]
        for val in results:
            assert 150 <= val <= 210
        # Ensure there is variation
        assert len(set(results)) > 1

    def test_itopya_store_routing_and_label(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        itopya_url = "https://www.itopya.com/oem-paketler"
        assert engine.get_store_label(itopya_url) == "İtopya"

        parsed = ParsedProduct(
            url="https://www.itopya.com/test-oem_h123",
            title="Test Itopya PC",
            normal_price=50000.0,
            is_in_stock=True
        )
        stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
        engine._process_product(parsed, category="OEM", stats=stats)

        saved = temp_db.get_product_by_url("https://www.itopya.com/test-oem_h123")
        assert saved is not None
        assert saved["store"] == "İtopya"

    def test_vip_7800x3d_triggers_on_minimal_price_drop(self, temp_config_file, temp_db):
        """Tests that 7800X3D bypasses standard noise thresholds and triggers on any real price drop."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.priority_keywords = ["7800x3d", "9800x3d"]
        engine.categories = []

        url = "https://www.itopya.com/amd-ryzen-7-7800x3d-islemci_u23500"
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5 İşlemci",
            store="İtopya",
            normal_price=19500.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="İşlemci",
        )

        # Drop: 19,500 -> 19,350 TL (150 TL drop, 0.77% < 5.0%) -> VIP Fast-Track MUST trigger!
        dropped = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5 İşlemci",
            normal_price=19350.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_called_once()
            call_kwargs = mock_send_drop.call_args[1]
            assert call_kwargs["is_vip"] is True
            assert stats["price_drops"] == 1

    def test_vip_9800x3d_triggers_on_minimal_price_drop(self, temp_config_file, temp_db):
        """Tests that 9800X3D bypasses standard noise thresholds and triggers on any real price drop."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.priority_keywords = ["7800x3d", "9800x3d"]
        engine.categories = []

        url = "https://www.itopya.com/amd-ryzen-7-9800x3d-islemci_u26500"
        temp_db.upsert_product(
            url=url,
            title="AMD Ryzen 7 9800X3D 5.2GHz AM5 İşlemci",
            store="İtopya",
            normal_price=24000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="İşlemci",
        )

        # Drop: 24,000 -> 23,800 TL (200 TL drop, 0.83% < 5.0%) -> VIP Fast-Track MUST trigger!
        dropped = ParsedProduct(
            url=url,
            title="AMD Ryzen 7 9800X3D 5.2GHz AM5 İşlemci",
            normal_price=23800.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_called_once()
            call_kwargs = mock_send_drop.call_args[1]
            assert call_kwargs["is_vip"] is True
            assert stats["price_drops"] == 1

    def test_non_vip_with_minimal_drop_is_filtered_as_noise(self, temp_config_file, temp_db):
        """Tests that standard (non-VIP) products with sub-threshold drops are filtered out."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.priority_keywords = ["7800x3d", "9800x3d"]
        engine.categories = []

        url = "https://www.itopya.com/intel-core-i7-14700k_u23000"
        temp_db.upsert_product(
            url=url,
            title="Intel Core i7 14700K 5.6GHz İşlemci",
            store="İtopya",
            normal_price=18000.0,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=True,
            category="İşlemci",
        )

        # Drop: 18,000 -> 17,850 TL (150 TL drop, 0.83% < 5.0%) -> Non-VIP must be silenced
        dropped = ParsedProduct(
            url=url,
            title="Intel Core i7 14700K 5.6GHz İşlemci",
            normal_price=17850.0,
            is_in_stock=True,
        )

        with patch.object(engine.scraper, "fetch_html", return_value="<html>mock</html>"), \
             patch.object(engine.scraper, "parse_product_page", return_value=dropped), \
             patch.object(engine.notifier, "send_price_drop", return_value=True) as mock_send_drop, \
             patch("time.sleep"):

            stats = engine.run_cycle()
            mock_send_drop.assert_not_called()
            assert stats["price_drops"] == 0

    def test_accessory_cable_does_not_pollute_db_or_trigger_target_alert(self, temp_config_file, temp_db):
        """Tests that accessories like 12VHPWR cables are rejected from GPU category and target alerts."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        engine.categories = []

        cable_url = "https://www.amazon.com.tr/dp/B0F9XWVYD7"
        cable = ParsedProduct(
            url=cable_url,
            title="AsiaHorse Hydrus 12VHPWR Modüler Kablo 12+4 Pin RTX 4090/4080/5080/5070",
            normal_price=1599.0,
            is_in_stock=True,
        )

        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(cable, category="Ekran Kartı", stats=stats)

            mock_send_target.assert_not_called()
            # Cable should NOT be saved in DB
            saved = temp_db.get_product_by_url(cable_url)
            assert saved is None

    def test_target_alert_respects_min_price_floor(self, temp_config_file, temp_db):
        """Tests that min_price prevents sub-floor anomaly hits."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        gpu_cheap = ParsedProduct(
            url="https://www.amazon.com.tr/dp/B0TESTCHEAP",
            title="GeForce RTX 5080 16GB Ekran Kartı",
            normal_price=1500.0,  # Below min_price floor (25,000 TL)
            is_in_stock=True,
        )
        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(gpu_cheap, category="Ekran Kartı", stats=stats)
            mock_send_target.assert_not_called()

    def test_genuine_gpu_triggers_target_alert(self, temp_config_file, temp_db):
        """Tests that a genuine RTX 5080 within [min_price, max_price] triggers target alert."""
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.target_alerts = [
            {"keyword": "5080", "min_price": 25000.0, "max_price": 95000.0, "label": "RTX 5080 Avı"}
        ]
        real_gpu = ParsedProduct(
            url="https://www.amazon.com.tr/dp/B0REAL5080",
            title="PNY GeForce RTX 5080 16GB GDDR7 Gaming Ekran Kartı",
            normal_price=89000.0,
            is_in_stock=True,
        )
        with patch.object(engine.notifier, "send_target_hit") as mock_send_target:
            stats = {"scanned_products": 0, "new_products": 0, "price_drops": 0, "restocks": 0, "errors": 0}
            engine._process_product(real_gpu, category="Ekran Kartı", stats=stats)
            mock_send_target.assert_called_once()






class TestPeriodicDiscovery:
    """Tests the periodic discovery search mechanism for general category searches."""

    def test_regular_category_always_due(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        reg_item = {"url": "https://www.vatanbilgisayar.com/ekran-karti", "category": "Ekran Kartı"}
        for cycle in range(1, 10):
            engine.current_cycle = cycle
            assert engine.is_target_due(reg_item) is True

    def test_discovery_category_cycle_cadence(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        engine.discovery_cycle_interval = 4
        disc_item = {"url": "https://www.amazon.com.tr/s?k=rtx+5090", "category": "Ekran Kartı", "discovery": True}

        # Cycle 1: Due
        engine.current_cycle = 1
        assert engine.is_target_due(disc_item) is True

        # Cycles 2, 3, 4: Skipped
        engine.current_cycle = 2
        assert engine.is_target_due(disc_item) is False
        engine.current_cycle = 3
        assert engine.is_target_due(disc_item) is False
        engine.current_cycle = 4
        assert engine.is_target_due(disc_item) is False

        # Cycle 5: Due again
        engine.current_cycle = 5
        assert engine.is_target_due(disc_item) is True

    def test_discovery_category_custom_interval(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = False
        custom_disc = {"url": "https://www.amazon.com.tr/s?k=rtx+5080", "category": "Ekran Kartı", "discovery": True, "cycle_interval": 2}

        engine.current_cycle = 1
        assert engine.is_target_due(custom_disc) is True
        engine.current_cycle = 2
        assert engine.is_target_due(custom_disc) is False
        engine.current_cycle = 3
        assert engine.is_target_due(custom_disc) is True

    def test_discovery_category_runs_on_baseline(self, temp_config_file, temp_db):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        engine.is_baseline_run = True
        engine.current_cycle = 2
        disc_item = {"url": "https://www.amazon.com.tr/s?k=rtx+5090", "category": "Ekran Kartı", "discovery": True}
        assert engine.is_target_due(disc_item) is True

    def test_file_watcher_init_and_detection(self, temp_config_file, temp_db, tmp_path):
        engine = PriceTrackerEngine(config_path=temp_config_file, db=temp_db)
        # Verify watcher initialized
        assert hasattr(engine, '_watched_files')
        assert len(engine._watched_files) > 0

        # With no file changes, check_for_code_changes returns None
        assert engine.check_for_code_changes() is None

        # Simulate a file modification
        test_file = tmp_path / 'dummy_script.py'
        test_file.write_text('# initial content', encoding='utf-8')
        engine._watched_files[str(test_file.resolve())] = test_file.stat().st_mtime - 5.0

        # Now check_for_code_changes should detect the change
        changed = engine.check_for_code_changes()
        assert changed == 'dummy_script.py'

    def test_countdown_hot_reload_exit(self):
        from unittest.mock import MagicMock
        dashboard = ConsoleDashboard()
        dashboard.is_interactive = True
        mock_checker = MagicMock(side_effect=[None, 'main.py'])

        with pytest.raises(SystemExit) as exc_info:
            dashboard.countdown(seconds=5, check_reload_fn=mock_checker)
        assert exc_info.value.code == 42
