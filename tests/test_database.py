import os
import sqlite3
import pytest
from fiyat_alarm_botu.database import Database


@pytest.fixture
def temp_db(tmp_path):
    """Fixture providing a clean temporary SQLite database instance."""
    db_file = tmp_path / "test_tracker.db"
    db = Database(db_path=str(db_file))
    db.init_db()
    return db


def test_init_db(temp_db):
    """Test that init_db creates 'products' and 'price_history' tables."""
    with sqlite3.connect(temp_db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [row[0] for row in cursor.fetchall()]

    assert "products" in tables
    assert "price_history" in tables


def test_upsert_new_product_baseline(temp_db):
    """
    Test baseline seeding:
    First insert should return is_new_product=True, is_price_drop=False.
    lowest_price and current_price should equal effective_price.
    Initial price_history entry should be recorded.
    """
    product_data, is_new, is_drop = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-product-1.html",
        title="MSI GeForce RTX 5080 Ventus",
        store="Vatan",
        normal_price=65472.0,
        campaign_price=62198.0,
        campaign_name="🌙 Gece'ye özel Sepette",
        is_in_stock=True,
        category="Ekran Kartı"
    )

    assert is_new is True
    assert is_drop is False
    assert product_data["url"] == "https://www.vatanbilgisayar.com/test-product-1.html"
    assert product_data["title"] == "MSI GeForce RTX 5080 Ventus"
    assert product_data["normal_price"] == 65472.0
    assert product_data["campaign_price"] == 62198.0
    assert product_data["current_price"] == 62198.0  # effective price from campaign
    assert product_data["lowest_price"] == 62198.0
    assert product_data["is_in_stock"] == 1
    assert product_data["category"] == "Ekran Kartı"

    # Check history record
    history = temp_db.get_product_history(product_data["id"])
    assert len(history) == 1
    assert history[0]["price"] == 62198.0
    assert history[0]["campaign_name"] == "🌙 Gece'ye özel Sepette"


def test_upsert_price_drop_detection(temp_db):
    """
    Test price drop detection:
    When a product's effective price drops, is_price_drop=True and lowest_price updates.
    """
    # 1. Baseline insert
    prod, is_new, is_drop = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-gpu.html",
        title="Asus RTX 5070 Dual",
        store="Vatan",
        normal_price=45000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
        category="Ekran Kartı"
    )
    assert is_new is True
    assert is_drop is False
    assert prod["current_price"] == 45000.0
    assert prod["lowest_price"] == 45000.0

    # 2. Price drop update
    prod_updated, is_new_2, is_drop_2 = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/test-gpu.html",
        title="Asus RTX 5070 Dual",
        store="Vatan",
        normal_price=45000.0,
        campaign_price=41999.0,
        campaign_name="🌙 Gece'ye özel Sepette",
        is_in_stock=True,
        category="Ekran Kartı"
    )
    assert is_new_2 is False
    assert is_drop_2 is True
    assert prod_updated["current_price"] == 41999.0
    assert prod_updated["lowest_price"] == 41999.0

    # History should have 2 entries
    history = temp_db.get_product_history(prod["id"])
    assert len(history) == 2
    assert history[0]["price"] == 45000.0
    assert history[1]["price"] == 41999.0


def test_upsert_price_same_or_higher(temp_db):
    """
    When effective price stays the same or increases,
    is_price_drop=False and lowest_price remains at the previous lowest.
    """
    # 1. Initial product at 50000
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/ram-kit.html",
        title="Corsair 32GB DDR5 6000MHz",
        store="Vatan",
        normal_price=5000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )

    # 2. Same price check
    prod_same, is_new_same, is_drop_same = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/ram-kit.html",
        title="Corsair 32GB DDR5 6000MHz",
        store="Vatan",
        normal_price=5000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    assert is_new_same is False
    assert is_drop_same is False
    assert prod_same["current_price"] == 5000.0
    assert prod_same["lowest_price"] == 5000.0

    # 3. Price increase check
    prod_higher, is_new_high, is_drop_high = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/ram-kit.html",
        title="Corsair 32GB DDR5 6000MHz",
        store="Vatan",
        normal_price=5500.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    assert is_new_high is False
    assert is_drop_high is False
    assert prod_higher["current_price"] == 5500.0
    assert prod_higher["lowest_price"] == 5000.0  # lowest preserved!


def test_zero_or_negative_price_never_triggers_drop_or_corrupts_lowest(temp_db):
    """
    Test edge-case protection:
    If a product becomes unpriced (price=0.0 or None), it must NEVER be detected as
    a price drop, must not overwrite lowest_price with 0, and must not log to price_history.
    """
    # 1. Product exists at 17,459 TL
    prod, is_new, is_drop = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/xpg-ram.html",
        title="XPG 16GB DDR5 6000MHz",
        store="Vatan Bilgisayar",
        normal_price=17459.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    assert is_new is True
    assert prod["current_price"] == 17459.0
    assert prod["lowest_price"] == 17459.0

    # 2. Product scraped with 0.0 TL (e.g. out of stock / missing price badge)
    prod_zero, is_new_zero, is_drop_zero = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/xpg-ram.html",
        title="XPG 16GB DDR5 6000MHz",
        store="Vatan Bilgisayar",
        normal_price=0.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=False,
    )
    assert is_new_zero is False
    assert is_drop_zero is False  # Must NOT trigger 100% price drop!
    assert prod_zero["current_price"] == 17459.0  # Retains last known positive price
    assert prod_zero["lowest_price"] == 17459.0  # Lowest must NOT be 0!
    assert prod_zero["is_in_stock"] == 0

    # History should still only have the initial 17,459 record
    hist = temp_db.get_product_history(prod["id"])
    assert len(hist) == 1
    assert hist[0]["price"] == 17459.0


def test_upsert_stock_status_change(temp_db):
    """Test stock status update (in stock -> out of stock -> in stock)."""
    # In stock initially
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/cpu.html",
        title="AMD Ryzen 7 9800X3D",
        store="Vatan",
        normal_price=22000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    assert prod["is_in_stock"] == 1

    # Out of stock
    prod_oos, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/cpu.html",
        title="AMD Ryzen 7 9800X3D",
        store="Vatan",
        normal_price=22000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=False
    )
    assert prod_oos["is_in_stock"] == 0

    # Back in stock
    prod_back, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/cpu.html",
        title="AMD Ryzen 7 9800X3D",
        store="Vatan",
        normal_price=22000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    assert prod_back["is_in_stock"] == 1


def test_effective_price_rules(temp_db):
    """
    Test effective price logic:
    - campaign_price > 0 => effective = campaign_price
    - campaign_price is None or 0 => effective = normal_price
    """
    # Campaign price 0 -> should fall back to normal_price
    prod_zero_camp, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/monitor.html",
        title="OLED Monitor 240Hz",
        store="Vatan",
        normal_price=30000.0,
        campaign_price=0.0,
        campaign_name="",
        is_in_stock=True
    )
    assert prod_zero_camp["current_price"] == 30000.0

    # Campaign price None -> should fall back to normal_price
    prod_none_camp, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/monitor-2.html",
        title="IPS Monitor 165Hz",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    assert prod_none_camp["current_price"] == 10000.0


def test_get_all_products(temp_db):
    """Test retrieving all products as a list of dicts."""
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/p1.html",
        title="Product 1",
        store="Vatan",
        normal_price=100.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/p2.html",
        title="Product 2",
        store="Vatan",
        normal_price=200.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )

    all_prods = temp_db.get_all_products()
    assert len(all_prods) == 2
    urls = [p["url"] for p in all_prods]
    assert "https://www.vatanbilgisayar.com/p1.html" in urls
    assert "https://www.vatanbilgisayar.com/p2.html" in urls


def test_get_product_by_url_and_record_history_direct(temp_db):
    """Test get_product_by_url and direct record_history usage."""
    # Not found
    assert temp_db.get_product_by_url("https://nonexistent.com") is None

    # Upsert product
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/direct-history.html",
        title="Direct History Test",
        store="Vatan",
        normal_price=1000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )

    found = temp_db.get_product_by_url("https://www.vatanbilgisayar.com/direct-history.html")
    assert found is not None
    assert found["id"] == prod["id"]

    # Direct record history
    temp_db.record_history(prod["id"], 950.0, campaign_name="Flash Sale")
    history = temp_db.get_product_history(prod["id"])
    assert len(history) == 2
    assert history[1]["price"] == 950.0
    assert history[1]["campaign_name"] == "Flash Sale"


def test_extract_model_token():
    from fiyat_alarm_botu.database import extract_model_token
    assert extract_model_token("MSI GeForce RTX 5090 SUPRIM LIQUID 32GB") == "RTX 5090"
    assert extract_model_token("ASUS ROG Strix RTX 5080 16GB Gaming") == "RTX 5080"
    assert extract_model_token("GIGABYTE RTX 4070 Ti SUPER Windforce") == "RTX 4070 TI SUPER"
    assert extract_model_token("AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5") == "7800X3D"
    assert extract_model_token("Intel Core i9 14900KF Soket 1700") == "14900KF"
    assert extract_model_token("Razer DeathAdder V3 Pro Mouse") is None


def test_find_peer_benchmark(temp_db):
    """Tests peer benchmark detection for newly discovered high-end items (e.g. RTX 5090)."""
    # 1. Initially empty -> None
    assert temp_db.find_peer_benchmark("MSI RTX 5090 Suprim") is None

    # 2. Add an RTX 5090 at 400.000 TL
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/rtx-5090-asus.html",
        title="ASUS ROG Strix GeForce RTX 5090 32GB",
        store="Vatan",
        normal_price=410000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    # Add second RTX 5090 at 390.000 TL
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/rtx-5090-msi.html",
        title="MSI Gaming Trio GeForce RTX 5090 32GB",
        store="Vatan",
        normal_price=390000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )

    # 3. Query peer benchmark for a new incoming RTX 5090
    benchmark = temp_db.find_peer_benchmark("ZOTAC Gaming GeForce RTX 5090 Trinity")
    assert benchmark is not None
    assert benchmark["model_key"] == "RTX 5090"
    assert benchmark["count"] == 2
    assert benchmark["min_price"] == 390000.0
    assert benchmark["avg_price"] == 400000.0


def test_delete_product_by_id_and_url(temp_db):
    """Tests product deletion by ID and by URL."""
    prod1, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/item1.html",
        title="Item 1",
        store="Vatan",
        normal_price=1000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    prod2, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/item2.html",
        title="Item 2",
        store="Vatan",
        normal_price=2000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )

    # Delete by ID
    assert temp_db.delete_product(prod1["id"]) is True
    assert temp_db.get_product_by_url(prod1["url"]) is None
    # Deleting again returns False
    assert temp_db.delete_product(prod1["id"]) is False

    # Delete by URL
    assert temp_db.delete_product(prod2["url"]) is True
    assert temp_db.get_product_by_url(prod2["url"]) is None
    assert temp_db.delete_product("https://nonexistent.com") is False


def test_search_products(temp_db):
    """Tests full-text LIKE search for products by title or url."""
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/rtx-5080.html",
        title="MSI GeForce RTX 5080 Ventus",
        store="Vatan",
        normal_price=60000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/rtx-5090.html",
        title="ASUS ROG Strix RTX 5090 Gaming",
        store="Vatan",
        normal_price=120000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/ryzen-7800x3d.html",
        title="AMD Ryzen 7 7800X3D Processor",
        store="Vatan",
        normal_price=18000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )

    # Search for "5090"
    results = temp_db.search_products("5090")
    assert len(results) == 1
    assert "5090" in results[0]["title"]

    # Search for "RTX" -> 2 items ordered by price
    rtx_results = temp_db.search_products("RTX")
    assert len(rtx_results) == 2
    assert rtx_results[0]["current_price"] <= rtx_results[1]["current_price"]

    # Search for non-existent
    assert len(temp_db.search_products("Playstation")) == 0


def test_custom_targets_crud(temp_db):
    """Tests adding, retrieving, and deleting custom targets for dynamic tracking."""
    # Add target
    ok = temp_db.add_custom_target(
        url="https://www.vatanbilgisayar.com/custom-cat/",
        category="Özel Kategori",
        target_price=25000.0,
    )
    assert ok is True

    targets = temp_db.get_custom_targets()
    assert len(targets) == 1
    assert targets[0]["url"] == "https://www.vatanbilgisayar.com/custom-cat/"
    assert targets[0]["target_price"] == 25000.0

    # Duplicate add should return False or update
    assert temp_db.add_custom_target("https://www.vatanbilgisayar.com/custom-cat/") is False

    # Delete target
    deleted = temp_db.delete_custom_target("https://www.vatanbilgisayar.com/custom-cat/")
    assert deleted is True
    assert len(temp_db.get_custom_targets()) == 0

def test_delete_product_cascades_to_price_history(temp_db):
    """Tests that deleting a product also deletes all linked price_history entries via ON DELETE CASCADE."""
    url = "https://www.vatanbilgisayar.com/cascade-test.html"
    prod, _, _ = temp_db.upsert_product(
        url=url,
        title="Cascade Test Product",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )
    prod_id = prod["id"]

    # Trigger a price drop so history has records
    temp_db.upsert_product(
        url=url,
        title="Cascade Test Product",
        store="Vatan",
        normal_price=9000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True
    )

    history = temp_db.get_product_history(prod_id)
    assert len(history) >= 2

    # Delete product
    assert temp_db.delete_product(prod_id) is True

    # Check that product is gone
    assert temp_db.get_product_by_url(url) is None

    # Check that price_history is also cascade deleted
    history_after = temp_db.get_product_history(prod_id)
    assert len(history_after) == 0

