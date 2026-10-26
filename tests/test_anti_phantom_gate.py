import pytest
from unittest.mock import MagicMock, patch
from scrapers.base import ParsedProduct
from main import PriceTrackerEngine
from database import Database

@pytest.fixture
def mock_engine(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    db = Database(str(db_file))
    db.init_db()

    with patch("main.Database", return_value=db), \
         patch("main.TelegramNotifier"), \
         patch("main.DiscordNotifier"):
        engine = PriceTrackerEngine()
        engine.db = db
        engine.is_baseline_run = False
        yield engine

def test_anti_phantom_stale_card_suppressed(mock_engine):
    """
    If a category card reports 105,499 TL, but the live detail page is 114,819 TL,
    the alert MUST be cancelled, and DB must store 114,819 TL (not the phantom price).
    """
    url = "https://www.incehesap.com/quantum-max-oem-paket-fiyati-83739/"
    # Seed DB with initial price 114,819 TL
    mock_engine.db.upsert_product(
        url=url,
        title="Quantum Max",
        store="İncehesap",
        normal_price=114819.0,
        is_in_stock=True,
    )

    # Category card parser returns phantom 105,499 TL
    card_prod = ParsedProduct(
        url=url,
        title="Quantum Max (Card)",
        normal_price=105499.0,
        is_in_stock=True,
    )

    # Mock scraper detail verification to return the live true price 114,819 TL
    mock_scraper = MagicMock()
    mock_scraper.fetch_html.return_value = "<html>mock</html>"
    mock_scraper.parse_product_page.return_value = ParsedProduct(
        url=url,
        title="Quantum Max (Detail)",
        normal_price=114819.0,
        is_in_stock=True,
    )

    with patch.object(mock_engine, "get_scraper_for_url", return_value=mock_scraper):
        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}
        mock_engine._process_product(card_prod, category="Hazır Sistem", stats=stats, is_detail_page=False)

    # Notification must NOT be sent
    assert mock_engine.notifier.send_price_drop.call_count == 0

    # DB price must remain 114,819 TL
    prod = mock_engine.db.get_product_by_url(url)
    assert prod["current_price"] == 114819.0

    # Price history should NOT have recorded the phantom 105,499 TL
    history = mock_engine.db.get_product_history(prod["id"])
    prices = [h["price"] for h in history]
    assert 105499.0 not in prices

    # Stale card cache should be populated
    assert mock_engine._stale_card_cache.get(url) == 105499.0

def test_anti_phantom_verification_failure_suppresses_alarm(mock_engine):
    """
    If detail verification fails with ConnectionError (e.g. Cloudflare 403),
    the bot MUST NOT fall through to send_price_drop.
    """
    url = "https://www.incehesap.com/quantum-max-oem-paket-fiyati-83739/"
    mock_engine.db.upsert_product(
        url=url,
        title="Quantum Max",
        store="İncehesap",
        normal_price=114819.0,
        is_in_stock=True,
    )

    card_prod = ParsedProduct(
        url=url,
        title="Quantum Max",
        normal_price=105499.0,
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_scraper.fetch_html.side_effect = ConnectionError("Cloudflare 403")

    with patch.object(mock_engine, "get_scraper_for_url", return_value=mock_scraper):
        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}
        mock_engine._process_product(card_prod, category="Hazır Sistem", stats=stats, is_detail_page=False)

    # MUST NOT send notification
    assert mock_engine.notifier.send_price_drop.call_count == 0

    # DB price must remain untouched at 114,819 TL
    prod = mock_engine.db.get_product_by_url(url)
    assert prod["current_price"] == 114819.0

def test_anti_phantom_out_of_stock_suppresses_alarm(mock_engine):
    """
    If detail page says out-of-stock, alarm must be suppressed and DB updated to out-of-stock.
    """
    url = "https://www.incehesap.com/quantum-max-oem-paket-fiyati-83739/"
    mock_engine.db.upsert_product(
        url=url,
        title="Quantum Max",
        store="İncehesap",
        normal_price=114819.0,
        is_in_stock=True,
    )

    card_prod = ParsedProduct(
        url=url,
        title="Quantum Max",
        normal_price=105499.0,
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_scraper.fetch_html.return_value = "<html>mock</html>"
    mock_scraper.parse_product_page.return_value = ParsedProduct(
        url=url,
        title="Quantum Max",
        normal_price=105499.0,
        is_in_stock=False,  # Out of stock!
    )

    with patch.object(mock_engine, "get_scraper_for_url", return_value=mock_scraper):
        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}
        mock_engine._process_product(card_prod, category="Hazır Sistem", stats=stats, is_detail_page=False)

    # MUST NOT send notification
    assert mock_engine.notifier.send_price_drop.call_count == 0

    # DB stock must be False
    prod = mock_engine.db.get_product_by_url(url)
    assert prod["is_in_stock"] == 0

def test_genuine_discount_passes_and_alerts(mock_engine):
    """
    If live detail verification confirms a real price drop, alarm MUST be sent.
    """
    url = "https://www.vatanbilgisayar.com/macbook-air.html"
    mock_engine.db.upsert_product(
        url=url,
        title="MacBook Air M5",
        store="Vatan Bilgisayar",
        normal_price=116249.0,
        is_in_stock=True,
    )

    card_prod = ParsedProduct(
        url=url,
        title="MacBook Air M5",
        normal_price=110399.0,
        is_in_stock=True,
    )

    mock_scraper = MagicMock()
    mock_scraper.fetch_html.return_value = "<html>mock</html>"
    mock_scraper.parse_product_page.return_value = ParsedProduct(
        url=url,
        title="MacBook Air M5",
        normal_price=110399.0,
        is_in_stock=True,
    )

    with patch.object(mock_engine, "get_scraper_for_url", return_value=mock_scraper):
        stats = {"scanned_products": 0, "price_drops": 0, "new_products": 0, "restocks": 0, "errors": 0}
        mock_engine._process_product(card_prod, category="Notebook", stats=stats, is_detail_page=False)

    # Notification MUST be sent
    assert mock_engine.notifier.send_price_drop.call_count == 1
    prod = mock_engine.db.get_product_by_url(url)
    assert prod["current_price"] == 110399.0
