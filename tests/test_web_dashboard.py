"""
Unit tests for FastAPI Web Dashboard.
Tests HTML rendering, API statistics, product search, chart generation, and adding custom targets.
"""

import pytest
from fastapi.testclient import TestClient

from database import Database
from web_dashboard import create_app


@pytest.fixture
def test_db(tmp_path):
    db_file = tmp_path / "dashboard_test.db"
    db = Database(str(db_file))
    db.init_db()

    # Seed sample products
    db.upsert_product(
        url="https://vatanbilgisayar.com/gpu-5080",
        title="MSI GeForce RTX 5080 Gaming Trio",
        store="Vatan",
        normal_price=85000.0,
        category="Ekran Kartı",
    )
    db.upsert_product(
        url="https://gaming.gen.tr/cpu-7800x3d",
        title="AMD Ryzen 7 7800X3D İşlemci",
        store="Gaming.gen.tr",
        normal_price=16500.0,
        campaign_price=14999.0,
        category="İşlemci",
    )
    return db


@pytest.fixture
def client(test_db):
    app = create_app(db=test_db)
    return TestClient(app)


class TestWebDashboardEndpoints:
    def test_dashboard_home_html(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "Fiyat Alarm Botu" in response.text
        assert "Kontrol Paneli" in response.text

    def test_api_stats(self, client):
        response = client.get("/api/stats")
        assert response.status_code == 200
        data = response.json()
        assert "total_products" in data
        assert data["total_products"] >= 2
        assert "stores_count" in data
        assert data["stores_count"] >= 2

    def test_api_products_list_and_search(self, client):
        # All products
        response = client.get("/api/products")
        assert response.status_code == 200
        items = response.json()
        assert len(items) == 2

        # Search query
        resp_search = client.get("/api/products?search=5080")
        assert resp_search.status_code == 200
        search_items = resp_search.json()
        assert len(search_items) == 1
        assert "5080" in search_items[0]["title"]

        # Store filter
        resp_store = client.get("/api/products?store=Gaming.gen.tr")
        assert resp_store.status_code == 200
        store_items = resp_store.json()
        assert len(store_items) == 1
        assert store_items[0]["store"] == "Gaming.gen.tr"

    def test_api_chart_generation(self, client, test_db):
        prods = test_db.get_all_products()
        prod_id = prods[0]["id"]
        response = client.get(f"/api/chart/{prod_id}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert len(response.content) > 100

    def test_api_add_target(self, client, test_db):
        payload = {
            "url": "https://tebilon.com/yeni-urun",
            "target_price": 5000.0,
            "category": "Monitör",
        }
        response = client.post("/api/add", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

        # Verify in database
        targets = test_db.get_custom_targets()
        urls = [t["url"] for t in targets]
        assert "https://tebilon.com/yeni-urun" in urls
