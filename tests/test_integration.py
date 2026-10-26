"""
End-to-End Multi-Cycle Integration Tests for Fiyat Alarm Botu (Task 7).

Simulates a real-world multi-cycle production pipeline:
  Cycle 1: Baseline seeding with 24 products from category HTML fixture.
           Suppresses Telegram alerts (spam prevention).
  Cycle 2: Night campaign discount activated on MSI RTX 5060 (65.472 TL -> 62.198 TL).
           Dispatches price drop notification, updates lowest_price and history.
  Cycle 3: New 25th product discovered in category listing.
           Dispatches new product notification.
  Cycle 4: Out-of-stock product (MSI RTX 4090) returns to stock.
           Dispatches restock notification.
  Database Verification:
           Direct SQL queries validating foreign keys, history chronologies,
           and exact table contents.
"""

from pathlib import Path
import sqlite3
from unittest.mock import MagicMock, patch
from bs4 import BeautifulSoup
import pytest
import yaml

from fiyat_alarm_botu.database import Database
from fiyat_alarm_botu.main import PriceTrackerEngine, parse_args
from fiyat_alarm_botu.notifier import TelegramNotifier
from fiyat_alarm_botu.scrapers.vatan import VatanScraper


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def base_category_html():
    """Loads raw category fixture HTML."""
    html_file = FIXTURES_DIR / "vatan_category_page.html"
    return html_file.read_text(encoding="utf-8")


@pytest.fixture
def product_detail_html():
    """Loads raw product detail fixture HTML."""
    html_file = FIXTURES_DIR / "vatan_product_detail.html"
    return html_file.read_text(encoding="utf-8")


@pytest.fixture
def integration_config(tmp_path):
    """Creates a temporary config YAML file tailored for integration testing."""
    config_dict = {
        "telegram": {
            "bot_token": "123456789:ABCDefGhIJklMNopQRstUVwxyz_1234567",
            "chat_id": "987654321",
        },
        "settings": {
            "interval_seconds": 60,
            "min_discount_tl": 100.0,
            "min_discount_percent": 1.0,
            "notify_on_new_product": True,
            "notify_on_restock_categories": True,
            "request_timeout_seconds": 5,
            "jitter_min_seconds": 0.0,
            "jitter_max_seconds": 0.0,
        },
        "categories": [
            {
                "url": "https://www.vatanbilgisayar.com/bilgisayar-parcalari/",
                "category": "Bilgisayar Parçaları",
            }
        ],
        "products": [],
    }
    cfg_path = tmp_path / "integration_config.yaml"
    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_dict, f)
    return str(cfg_path)


def _build_cycle_html_variants(base_html: str):
    """
    Constructs the 4 realistic HTML payloads for the multi-cycle test:
      - cycle_1_html: 24 products, MSI RTX 5060 has no night discount (price 65.472 TL).
      - cycle_2_html: 24 products, MSI RTX 5060 has night discount (price 62.198 TL).
      - cycle_3_html: 25 products (cycle 2 + Razer DeathAdder V3 Pro injected).
      - cycle_4_html: 25 products (cycle 3 + MSI RTX 4090 restocked).
    """
    # Cycle 1: Decompose night discount badge from MSI RTX 5060 so price starts at 65.472 TL
    soup1 = BeautifulSoup(base_html, "html.parser")
    for card in soup1.find_all(class_="product-list"):
        link = card.find("a", href=True)
        if link and "msi-rtx-5060" in link["href"]:
            camp = card.find(class_="productList-camp")
            if camp:
                camp.decompose()
            break
    cycle_1_html = str(soup1)

    # Cycle 2: Original base_html where MSI RTX 5060 has the night campaign badge (62.198 TL)
    cycle_2_html = base_html

    # Cycle 3: Inject 25th product into cycle 2 HTML
    card_25_html = """
    <div class="product-list product-list--list-page">
        <a class="product-list-link" href="https://www.vatanbilgisayar.com/razer-deathadder-v3-pro.html"></a>
        <div class="product-list__product-name">
            <h3>Razer DeathAdder V3 Pro Kablosuz Mouse</h3>
        </div>
        <div class="product-list__cost">
            <span class="product-list__price">4.299 TL</span>
        </div>
    </div>
    """
    soup3 = BeautifulSoup(cycle_2_html, "html.parser")
    wrapper = soup3.find(class_="wrapper-product-list")
    assert wrapper is not None, "wrapper-product-list not found in fixture"
    new_card_tag = BeautifulSoup(card_25_html, "html.parser").find("div")
    wrapper.append(new_card_tag)
    cycle_3_html = str(soup3)

    # Cycle 4: In cycle 3 HTML, restock MSI RTX 4090 by removing out-of-stock class and button
    soup4 = BeautifulSoup(cycle_3_html, "html.parser")
    for card in soup4.find_all(class_="product-list"):
        link = card.find("a", href=True)
        if link and "msi-rtx-4090" in link["href"]:
            card["class"] = [
                c for c in card.get("class", []) if c not in ("out-of-stock", "sold-out", "tukendi")
            ]
            stock_elem = card.find(class_="product-list__stock")
            if stock_elem:
                stock_elem.decompose()
            break
    cycle_4_html = str(soup4)

    return cycle_1_html, cycle_2_html, cycle_3_html, cycle_4_html


class TestEndToEndIntegration:
    """Multi-cycle integration test suite simulating real-world scanning sessions."""

    def test_multi_cycle_end_to_end_pipeline(
        self, base_category_html, integration_config, tmp_path
    ):
        """
        Executes a 4-cycle end-to-end integration scenario:
        1. Cycle 1: Baseline seeding of 24 items (0 notifications, baseline toggle).
        2. Cycle 2: Night campaign price drop (-3.274 TL on MSI RTX 5060 -> 1 price drop alert).
        3. Cycle 3: New 25th product discovered (Razer mouse -> 1 new product alert).
        4. Cycle 4: Restock event (MSI RTX 4090 back in stock -> 1 restock alert).
        5. Direct database audit with SQL queries.
        """
        db_path = str(tmp_path / "integration_tracker.db")

        # Initialize real components
        db = Database(db_path)
        scraper = VatanScraper()
        notifier = TelegramNotifier(
            bot_token="123456789:ABCDefGhIJklMNopQRstUVwxyz_1234567",
            chat_id="987654321",
        )
        engine = PriceTrackerEngine(
            config_path=integration_config,
            db=db,
            scraper=scraper,
            notifier=notifier,
        )

        # Initial invariant checks
        assert engine.is_baseline_run is True
        assert len(db.get_all_products()) == 0

        c1_html, c2_html, c3_html, c4_html = _build_cycle_html_variants(base_category_html)

        # Spies and mocks for Telegram notifications
        # Note: We spy on the high-level notifier methods and mock network session.post
        with patch.object(notifier, "send_price_drop", wraps=notifier.send_price_drop) as spy_price_drop, \
             patch.object(notifier, "send_new_product", wraps=notifier.send_new_product) as spy_new_product, \
             patch.object(notifier, "send_restock", wraps=notifier.send_restock) as spy_restock, \
             patch.object(notifier.session, "post") as mock_tg_post, \
             patch("time.sleep"):

            # Telegram API mock response
            mock_tg_resp = MagicMock()
            mock_tg_resp.status_code = 200
            mock_tg_resp.json.return_value = {"ok": True, "result": {"message_id": 1001}}
            mock_tg_post.return_value = mock_tg_resp

            # =========================================================================
            # CYCLE 1: BASELINE SEEDING
            # =========================================================================
            with patch.object(scraper, "fetch_html", return_value=c1_html):
                stats_c1 = engine.run_cycle()

            # Baseline assertions
            assert stats_c1["scanned_categories"] == 1
            assert stats_c1["scanned_products"] == 24
            assert stats_c1["new_products"] == 24
            assert stats_c1["price_drops"] == 0
            assert stats_c1["restocks"] == 0
            assert stats_c1["errors"] == 0

            # Telegram spam prevention verification: zero notifications sent!
            spy_new_product.assert_not_called()
            spy_price_drop.assert_not_called()
            spy_restock.assert_not_called()
            mock_tg_post.assert_not_called()

            # Engine state transition: baseline seeding is now complete
            assert engine.is_baseline_run is False

            # Verify Database post-Cycle 1
            all_prods_c1 = db.get_all_products()
            assert len(all_prods_c1) == 24

            msi_c1 = db.get_product_by_url("https://www.vatanbilgisayar.com/msi-rtx-5060.html")
            assert msi_c1 is not None
            assert msi_c1["current_price"] == 65472.0
            assert msi_c1["lowest_price"] == 65472.0
            assert msi_c1["is_in_stock"] == 1
            assert msi_c1["campaign_price"] is None

            rtx4090_c1 = db.get_product_by_url("https://www.vatanbilgisayar.com/msi-rtx-4090-gaming-x-trio.html")
            assert rtx4090_c1 is not None
            assert rtx4090_c1["is_in_stock"] == 0

            # =========================================================================
            # CYCLE 2: NIGHT CAMPAIGN PRICE DROP (MSI RTX 5060: 65.472 TL -> 62.198 TL)
            # =========================================================================
            def mock_fetch_c2(url, *args, **kwargs):
                if "msi-rtx-5060" in url:
                    return '''<div class="product-detail">
                        <h1 class="product-list__product-name">INTEL I5 14600KF - RTX 5060 - H610M</h1>
                        <span class="product-list__price">62.198 TL</span>
                    </div>'''
                return c2_html

            with patch.object(scraper, "fetch_html", side_effect=mock_fetch_c2):
                stats_c2 = engine.run_cycle()

            assert stats_c2["scanned_categories"] == 1
            assert stats_c2["scanned_products"] == 24
            assert stats_c2["new_products"] == 0
            assert stats_c2["price_drops"] == 1
            assert stats_c2["restocks"] == 0
            assert stats_c2["errors"] == 0

            # Exactly 1 price drop notification triggered
            spy_price_drop.assert_called_once()
            drop_call_kwargs = spy_price_drop.call_args
            assert drop_call_kwargs[1]["old_price"] == 65472.0
            assert drop_call_kwargs[1]["new_price"] == 62198.0
            assert drop_call_kwargs[1]["is_lowest"] is True

            # Verify message payload posted to Telegram
            assert mock_tg_post.call_count == 1
            tg_payload = mock_tg_post.call_args[1]["json"]
            assert "62.198 TL" in tg_payload["text"]
            assert "65.472 TL" in tg_payload["text"]
            assert "Gece'ye özel" in tg_payload["text"]

            # Verify Database post-Cycle 2
            msi_c2 = db.get_product_by_url("https://www.vatanbilgisayar.com/msi-rtx-5060.html")
            assert msi_c2["current_price"] == 62198.0
            assert msi_c2["lowest_price"] == 62198.0
            assert msi_c2["campaign_price"] == 62198.0
            assert "Gece'ye özel" in msi_c2["campaign_name"]

            # History check for MSI RTX 5060
            msi_history = db.get_product_history(msi_c2["id"])
            assert len(msi_history) == 2
            assert msi_history[0]["price"] == 65472.0
            assert msi_history[1]["price"] == 62198.0

            # =========================================================================
            # CYCLE 3: NEW PRODUCT DISCOVERED (Razer DeathAdder V3 Pro @ 4.299 TL)
            # =========================================================================
            with patch.object(scraper, "fetch_html", return_value=c3_html):
                stats_c3 = engine.run_cycle()

            assert stats_c3["scanned_categories"] == 1
            assert stats_c3["scanned_products"] == 25
            assert stats_c3["new_products"] == 1
            assert stats_c3["price_drops"] == 0
            assert stats_c3["restocks"] == 0
            assert stats_c3["errors"] == 0

            # Exactly 1 new product notification triggered
            spy_new_product.assert_called_once()
            new_prod_arg = spy_new_product.call_args[0][0]
            assert "Razer DeathAdder V3 Pro" in new_prod_arg["title"]
            assert new_prod_arg["current_price"] == 4299.0

            # Telegram post count is now 2 (1 drop + 1 new product)
            assert mock_tg_post.call_count == 2
            tg_payload_c3 = mock_tg_post.call_args[1]["json"]
            assert "YENİ ÜRÜN" in tg_payload_c3["text"]
            assert "Razer DeathAdder" in tg_payload_c3["text"]
            assert "4.299 TL" in tg_payload_c3["text"]

            # Verify Database post-Cycle 3
            all_prods_c3 = db.get_all_products()
            assert len(all_prods_c3) == 25

            razer_row = db.get_product_by_url("https://www.vatanbilgisayar.com/razer-deathadder-v3-pro.html")
            assert razer_row is not None
            assert razer_row["current_price"] == 4299.0
            assert razer_row["lowest_price"] == 4299.0

            # =========================================================================
            # CYCLE 4: RESTOCK EVENT (MSI RTX 4090 out-of-stock -> in-stock)
            # =========================================================================
            with patch.object(scraper, "fetch_html", return_value=c4_html):
                stats_c4 = engine.run_cycle()

            assert stats_c4["scanned_categories"] == 1
            assert stats_c4["scanned_products"] == 25
            assert stats_c4["new_products"] == 0
            assert stats_c4["price_drops"] == 0
            assert stats_c4["restocks"] == 1
            assert stats_c4["errors"] == 0

            # Exactly 1 restock notification triggered
            spy_restock.assert_called_once()
            restock_arg = spy_restock.call_args[0][0]
            assert "MSI GeForce RTX 4090" in restock_arg["title"]
            assert restock_arg["is_in_stock"] == 1

            # Telegram post count is now 3 (1 drop + 1 new + 1 restock)
            assert mock_tg_post.call_count == 3
            tg_payload_c4 = mock_tg_post.call_args[1]["json"]
            assert "STOK GELDİ" in tg_payload_c4["text"]
            assert "RTX 4090" in tg_payload_c4["text"]

            # Verify Database post-Cycle 4
            rtx4090_c4 = db.get_product_by_url("https://www.vatanbilgisayar.com/msi-rtx-4090-gaming-x-trio.html")
            assert rtx4090_c4["is_in_stock"] == 1

            # =========================================================================
            # DIRECT SQL DATABASE AUDIT
            # =========================================================================
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 1. Total product count
            cursor.execute("SELECT COUNT(*) AS cnt FROM products;")
            assert cursor.fetchone()["cnt"] == 25

            # 2. Total price history count (24 baseline + 1 price drop + 1 new product = 26)
            cursor.execute("SELECT COUNT(*) AS cnt FROM price_history;")
            assert cursor.fetchone()["cnt"] == 26

            # 3. Foreign key consistency (zero orphaned history records)
            cursor.execute("""
                SELECT COUNT(*) AS cnt
                FROM price_history ph
                LEFT JOIN products p ON ph.product_id = p.id
                WHERE p.id IS NULL;
            """)
            assert cursor.fetchone()["cnt"] == 0

            # 4. In-stock vs out-of-stock count: all 25 products are now in stock
            cursor.execute("SELECT COUNT(*) AS cnt FROM products WHERE is_in_stock = 1;")
            assert cursor.fetchone()["cnt"] == 25

            # 5. MSI RTX 5060 price history timeline
            cursor.execute("""
                SELECT ph.price, ph.campaign_name
                FROM price_history ph
                JOIN products p ON ph.product_id = p.id
                WHERE p.url = 'https://www.vatanbilgisayar.com/msi-rtx-5060.html'
                ORDER BY ph.id ASC;
            """)
            msi_sql_history = cursor.fetchall()
            assert len(msi_sql_history) == 2
            assert msi_sql_history[0]["price"] == 65472.0
            assert msi_sql_history[0]["campaign_name"] is None
            assert msi_sql_history[1]["price"] == 62198.0
            assert "Gece'ye özel" in msi_sql_history[1]["campaign_name"]

            # 6. Dip Fiyat (lowest_price) invariant: lowest_price <= current_price
            cursor.execute("SELECT COUNT(*) AS cnt FROM products WHERE lowest_price > current_price;")
            assert cursor.fetchone()["cnt"] == 0

            conn.close()

    def test_direct_product_detail_page_end_to_end(
        self, product_detail_html, tmp_path
    ):
        """
        Tests end-to-end flow for directly watched single product detail URLs.
        Cycle 1 seeds product into DB.
        Cycle 2 simulates price decrease on product page.
        """
        db_path = str(tmp_path / "direct_product.db")
        db = Database(db_path)
        scraper = VatanScraper()
        notifier = TelegramNotifier(bot_token="123456:FAKE", chat_id="99999")

        # Config with single direct product URL
        product_url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x3d.html"
        cfg_dict = {
            "telegram": {"bot_token": "123456:FAKE", "chat_id": "99999"},
            "settings": {
                "min_discount_tl": 50.0,
                "min_discount_percent": 1.0,
                "jitter_min_seconds": 0.0,
                "jitter_max_seconds": 0.0,
            },
            "categories": [],
            "products": [{"url": product_url, "category": "İşlemci"}],
        }
        cfg_path = tmp_path / "direct_cfg.yaml"
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg_dict, f)

        engine = PriceTrackerEngine(
            config_path=str(cfg_path),
            db=db,
            scraper=scraper,
            notifier=notifier,
        )

        # Baseline: HTML has 17.499 TL campaign price
        with patch.object(scraper, "fetch_html", return_value=product_detail_html), \
             patch.object(notifier, "send_price_drop") as mock_drop, \
             patch("time.sleep"):

            stats1 = engine.run_cycle()
            assert stats1["scanned_products"] == 1
            assert stats1["new_products"] == 1
            mock_drop.assert_not_called()
            assert engine.is_baseline_run is False

        # Cycle 2: Price drops to 16.499 TL (1000 TL saving)
        c2_html = product_detail_html.replace("17.499 TL", "16.499 TL")
        with patch.object(scraper, "fetch_html", return_value=c2_html), \
             patch.object(notifier, "send_price_drop") as mock_drop, \
             patch("time.sleep"):

            stats2 = engine.run_cycle()
            assert stats2["price_drops"] == 1
            mock_drop.assert_called_once()
            call_kwargs = mock_drop.call_args[1]
            assert call_kwargs["old_price"] == 17499.0
            assert call_kwargs["new_price"] == 16499.0
            assert call_kwargs["is_lowest"] is True

        prod = db.get_product_by_url(product_url)
        assert prod["current_price"] == 16499.0
        assert prod["lowest_price"] == 16499.0

    def test_cli_single_run_execution(self, base_category_html, integration_config, tmp_path):
        """
        Validates CLI argument parsing and --single-run mode via main() execution.
        """
        db_path = str(tmp_path / "cli_test.db")

        test_args = [
            "--single-run",
            "--config", integration_config,
            "--db", db_path,
        ]

        # Patch parse_args to supply test arguments
        with patch("sys.argv", ["main.py"] + test_args), \
             patch("requests.Session.get") as mock_get, \
             patch("time.sleep"):

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.text = base_category_html
            mock_get.return_value = mock_resp

            from fiyat_alarm_botu.main import main
            # Should execute a single cycle and return cleanly without exceptions
            main()

        # Verify DB was initialized and populated by the single run
        db = Database(db_path)
        all_prods = db.get_all_products()
        assert len(all_prods) == 24
