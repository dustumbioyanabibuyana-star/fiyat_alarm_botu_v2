import pytest
import sqlite3
from database import Database


@pytest.fixture
def temp_db(tmp_path):
    db_file = tmp_path / "test_coupon.db"
    db = Database(db_path=str(db_file))
    db.init_db()
    return db


def test_database_coupon_migration_and_upsert(temp_db):
    # Verify columns exist
    with temp_db._get_connection() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(products)").fetchall()]
        assert "coupon_discount" in cols
        assert "coupon_description" in cols

    # Upsert product with coupon
    prod, is_new, is_drop = temp_db.upsert_product(
        url="https://example.com/p1",
        title="AMD Ryzen 7 7800X3D İşlemci",
        store="Hepsiburada",
        normal_price=15000.0,
        coupon_discount=1000.0,
        coupon_description="1.000 TL Satıcı Kuponu",
        category="İşlemci",
    )

    assert is_new is True
    assert is_drop is False
    # Effective price: 15000 - 1000 = 14000
    assert prod["current_price"] == 14000.0
    assert prod["coupon_discount"] == 1000.0
    assert prod["coupon_description"] == "1.000 TL Satıcı Kuponu"


def test_database_coupon_triggers_price_drop(temp_db):
    # Step 1: Baseline product without coupon at 15000 TL
    prod, is_new, is_drop = temp_db.upsert_product(
        url="https://example.com/p1",
        title="AMD Ryzen 7 7800X3D İşlemci",
        store="Hepsiburada",
        normal_price=15000.0,
        category="İşlemci",
    )
    assert prod["current_price"] == 15000.0
    assert is_drop is False

    # Step 2: Product gets 2000 TL coupon -> drops to 13000 TL
    prod2, is_new2, is_drop2 = temp_db.upsert_product(
        url="https://example.com/p1",
        title="AMD Ryzen 7 7800X3D İşlemci",
        store="Hepsiburada",
        normal_price=15000.0,
        coupon_discount=2000.0,
        coupon_description="2.000 TL Kupon",
        category="İşlemci",
    )
    assert is_new2 is False
    assert is_drop2 is True
    assert prod2["current_price"] == 13000.0
    assert prod2["coupon_discount"] == 2000.0
