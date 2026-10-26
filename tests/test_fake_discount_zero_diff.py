import pytest
from database import Database
from analytics import analyze_discount


@pytest.fixture
def temp_db(tmp_path):
    db_file = str(tmp_path / "test.db")
    db = Database(db_file)
    db.init_db()
    return db


def test_fake_discount_when_new_price_equals_median(temp_db):
    """
    When a store inflates price and drops it back to the exact median price,
    diff is 0. The badge must NOT say 'Normalden pahalı (0 TL)'.
    It must say 'Normal medyan fiyatta'.
    """
    prod, _, _ = temp_db.upsert_product(
        url="https://www.hepsiburada.com/msi-mag-274qpf-test.html",
        title="MSI 27 MAG 274QPF X32 Oyuncu Monitörü",
        store="Hepsiburada",
        normal_price=13949.07,
        is_in_stock=True,
    )
    prod_id = prod["id"]

    # Store inflates price to 19,454.67 TL
    temp_db.upsert_product(
        url="https://www.hepsiburada.com/msi-mag-274qpf-test.html",
        title="MSI 27 MAG 274QPF X32 Oyuncu Monitörü",
        store="Hepsiburada",
        normal_price=19454.67,
        is_in_stock=True,
    )

    # Store 'discounts' to 16,599.00 TL (median of [13949.07, 19454.67, 16599.0] is 16599.0)
    temp_db.upsert_product(
        url="https://www.hepsiburada.com/msi-mag-274qpf-test.html",
        title="MSI 27 MAG 274QPF X32 Oyuncu Monitörü",
        store="Hepsiburada",
        normal_price=16599.0,
        is_in_stock=True,
    )

    res = analyze_discount(
        db=temp_db,
        product_id=prod_id,
        new_price=16599.0,
        claimed_old_price=19454.67,
    )

    assert res["is_fake"] is True
    assert "(0 TL)" not in res["compact_badge"]
    assert "Normalden pahalı (0 TL)" not in res["compact_badge"]
    assert "Normal medyan fiyatta" in res["compact_badge"]
    assert "13.949,07 TL" in res["compact_badge"]
