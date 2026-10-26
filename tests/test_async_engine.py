"""
Unit and integration tests for AsyncPriceTrackerEngine in Fiyat Alarm Botu v2.
Tests async cycle execution, concurrency speedups, domain semaphores, and error isolation.
"""

import asyncio
import time
from unittest.mock import MagicMock, patch
import pytest
import yaml

from database import Database
from main import PriceTrackerEngine
from scrapers.base import ParsedProduct


@pytest.fixture
def temp_async_config(tmp_path):
    """Creates a temporary config YAML file for async engine tests."""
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
            "jitter_min_seconds": 0.01,
            "jitter_max_seconds": 0.02,
        },
        "categories": [
            {
                "url": "https://www.vatanbilgisayar.com/oyuncu-monitoru/",
                "category": "Oyuncu Monitörü",
            },
            {
                "url": "https://www.mediamarkt.com.tr/tr/category/monitor.html",
                "category": "Oyuncu Monitörü",
            },
            {
                "url": "https://www.teknosa.com/monitor-c-119",
                "category": "Oyuncu Monitörü",
            },
        ],
        "products": [
            {
                "url": "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html",
                "category": "İşlemci",
            }
        ],
    }
    cfg_file = tmp_path / "async_config.yaml"
    with open(cfg_file, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f)
    return str(cfg_file)


@pytest.fixture
def temp_async_db(tmp_path):
    """Creates a clean temporary SQLite database."""
    db_path = str(tmp_path / "async_test.db")
    db = Database(db_path)
    db.init_db()
    return db


def test_run_cycle_async_basic(temp_async_config, temp_async_db):
    """Verifies that run_cycle_async scans categories and products and returns complete stats."""
    async def _run():
        mock_notifier = MagicMock()
        mock_notifier.is_configured.return_value = True

        engine = PriceTrackerEngine(
            config_path=temp_async_config,
            db=temp_async_db,
            notifier=mock_notifier,
        )

        prod_vatan = ParsedProduct(
            url="https://www.vatanbilgisayar.com/product-1.html",
            title="Test Monitor 27 inch 180Hz",
            normal_price=5000.0,
            is_in_stock=True,
        )
        prod_mm = ParsedProduct(
            url="https://www.mediamarkt.com.tr/product-2.html",
            title="Test Monitor MM 27 inch",
            normal_price=5100.0,
            is_in_stock=True,
        )
        prod_tek = ParsedProduct(
            url="https://www.teknosa.com/product-3.html",
            title="Test Monitor Teknosa 27 inch",
            normal_price=4900.0,
            is_in_stock=True,
        )

        with patch.object(engine.vatan_scraper, "fetch_html", return_value="<html>dummy</html>"), \
             patch.object(engine.vatan_scraper, "parse_category_page", return_value=[prod_vatan]), \
             patch.object(engine.vatan_scraper, "parse_product_page", return_value=prod_vatan), \
             patch.object(engine.mediamarkt_scraper, "fetch_html", return_value="<html>dummy</html>"), \
             patch.object(engine.mediamarkt_scraper, "parse_category_page", return_value=[prod_mm]), \
             patch.object(engine.teknosa_scraper, "fetch_html", return_value="<html>dummy</html>"), \
             patch.object(engine.teknosa_scraper, "parse_category_page", return_value=[prod_tek]):

            stats = await engine.run_cycle_async(max_concurrency_per_domain=2)

            assert stats["scanned_categories"] == 3
            assert stats["scanned_products"] >= 3
            assert stats["errors"] == 0

    asyncio.run(_run())


def test_run_cycle_async_parallel_speedup(temp_async_config, temp_async_db):
    """Verifies that async execution runs targets in parallel rather than sequentially."""
    async def _run():
        mock_notifier = MagicMock()
        mock_notifier.is_configured.return_value = True

        engine = PriceTrackerEngine(
            config_path=temp_async_config,
            db=temp_async_db,
            notifier=mock_notifier,
        )

        # Simulate 0.15s network latency per request
        def delayed_fetch(*args, **kwargs):
            time.sleep(0.15)
            return "<html>dummy</html>"

        with patch.object(engine.vatan_scraper, "fetch_html", side_effect=delayed_fetch), \
             patch.object(engine.vatan_scraper, "parse_category_page", return_value=[]), \
             patch.object(engine.vatan_scraper, "parse_product_page", return_value=None), \
             patch.object(engine.mediamarkt_scraper, "fetch_html", side_effect=delayed_fetch), \
             patch.object(engine.mediamarkt_scraper, "parse_category_page", return_value=[]), \
             patch.object(engine.teknosa_scraper, "fetch_html", side_effect=delayed_fetch), \
             patch.object(engine.teknosa_scraper, "parse_category_page", return_value=[]):

            t0 = time.time()
            # 3 categories + 1 product = 4 requests (0.15s each = 0.60s if sequential)
            stats = await engine.run_cycle_async(max_concurrency_per_domain=2)
            elapsed = time.time() - t0

            # In parallel across 3 stores, it should complete in under 0.45s
            assert elapsed < 0.45
            assert stats["errors"] == 0

    asyncio.run(_run())


def test_run_cycle_async_error_isolation(temp_async_config, temp_async_db):
    """Verifies that an error in one store does not break the other concurrent targets."""
    async def _run():
        mock_notifier = MagicMock()
        mock_notifier.is_configured.return_value = True

        engine = PriceTrackerEngine(
            config_path=temp_async_config,
            db=temp_async_db,
            notifier=mock_notifier,
        )

        def failing_fetch(*args, **kwargs):
            raise ConnectionError("Network failure")

        with patch.object(engine.vatan_scraper, "fetch_html", side_effect=failing_fetch), \
             patch.object(engine.mediamarkt_scraper, "fetch_html", return_value="<html>dummy</html>"), \
             patch.object(engine.mediamarkt_scraper, "parse_category_page", return_value=[]), \
             patch.object(engine.teknosa_scraper, "fetch_html", return_value="<html>dummy</html>"), \
             patch.object(engine.teknosa_scraper, "parse_category_page", return_value=[]):

            stats = await engine.run_cycle_async()

            # Vatan failed, but MediaMarkt and Teknosa succeeded!
            assert stats["errors"] >= 1
            assert stats["scanned_categories"] == 2

    asyncio.run(_run())


def test_run_forever_async_stops_at_max_cycles(temp_async_config, temp_async_db):
    """Verifies that run_forever with use_async=True executes async cycles and respects max_cycles."""
    mock_notifier = MagicMock()
    mock_notifier.is_configured.return_value = True

    engine = PriceTrackerEngine(
        config_path=temp_async_config,
        db=temp_async_db,
        notifier=mock_notifier,
    )

    async def fake_async_cycle():
        return {
            "scanned_categories": 3,
            "scanned_products": 3,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
        }

    with (
        patch.object(engine, "run_cycle_async", side_effect=fake_async_cycle) as mock_async_cycle,
        patch("asyncio.sleep"),
        patch("time.sleep"),
    ):

        engine.run_forever(max_cycles=2, use_async=True)

        assert mock_async_cycle.call_count == 2
