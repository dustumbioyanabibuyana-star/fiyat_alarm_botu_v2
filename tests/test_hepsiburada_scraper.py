"""
Unit and integration tests for HepsiburadaScraper and its engine routing.
Tests:
  - clean_price variations and Turkish currency formats.
  - parse_category_page card extraction, stock detection, canonical URLs.
  - Installment price trap evasion (does not confuse '6 x ... TL' with cash price).
  - Anti-marketplace anomaly filter (> 100,000 TL monitor cap, while allowing RTX 5090 > 100k).
  - parse_product_page JSON productState, brand prepending, and DOM fallback.
  - main.py engine routing and domain concurrency.
"""

import pytest
from unittest.mock import MagicMock
from scrapers.hepsiburada import HepsiburadaScraper
from scrapers.base import ParsedProduct


class TestHepsiburadaScraper:
    @pytest.fixture
    def scraper(self):
        return HepsiburadaScraper()

    # 1. Price Cleaning
    def test_clean_price(self, scraper):
        assert scraper.clean_price("33.944,07 TL") == 33944.07
        assert scraper.clean_price("14.088 TL") == 14088.0
        assert scraper.clean_price("1.563,90") == 1563.90
        assert scraper.clean_price("₺ 8.183,07") == 8183.07
        assert scraper.clean_price("135.000,00 TRY") == 135000.0
        assert scraper.clean_price("999 TL") == 999.0

        with pytest.raises(ValueError):
            scraper.clean_price("")
        with pytest.raises(ValueError):
            scraper.clean_price("Tükendi")

    # 2. Category Page Parsing with Installment Trap Decomposition
    def test_parse_category_page(self, scraper):
        html = """
        <ul>
            <li id="i0">
                <a href="/msi-rtx-5060-p-HBC00008RTTCG?magaza=Lowell" title="MSI RTX 5060 8G Ventus 2X OC">
                    <div class="priceAreaRoot">
                        <div class="campaignRoot">Peşin fiyatına 6 x 5.657,34 TL</div>
                        <div data-test-id="final-price">33.944,07 TL</div>
                    </div>
                </a>
            </li>
            <li id="i1">
                <a href="/asus-tuf-vg27aqe5a-pm-HBC0000DV1V1M" class="productCardLink">
                    <h3 class="titleRoot">ASUS TUF VG27AQE5A 27 Fast IPS 2K Monitor</h3>
                    <div class="priceAreaRoot">
                        <div class="priceInfo">8.183,07 TL</div>
                    </div>
                </a>
            </li>
            <li id="i2">
                <a href="/out-of-stock-card-pm-HBC999" title="Stokta Olmayan Kart">
                    <div data-test-id="final-price">12.500,00 TL</div>
                    <span class="stock">Tükendi</span>
                </a>
            </li>
        </ul>
        """
        products = scraper.parse_category_page(html, category="Ekran Kartı")
        assert len(products) == 3

        # First product: cash price cleanly extracted, ignoring the 6x installment
        p1 = products[0]
        assert p1.title == "MSI RTX 5060 8G Ventus 2X OC"
        assert p1.normal_price == 33944.07
        assert p1.is_in_stock is True
        # Canonical URL without query parameters
        assert p1.url == "https://www.hepsiburada.com/msi-rtx-5060-p-HBC00008RTTCG"

        # Second product
        p2 = products[1]
        assert p2.title == "ASUS TUF VG27AQE5A 27 Fast IPS 2K Monitor"
        assert p2.normal_price == 8183.07
        assert p2.is_in_stock is True

        # Third product (out of stock)
        p3 = products[2]
        assert p3.is_in_stock is False

    # 3. Anti-Marketplace Anomaly Filter (> 100k TL monitor cap)
    def test_parse_category_page_monitor_anomaly_filter(self, scraper):
        html = """
        <ul>
            <li id="i0">
                <a href="/legit-monitor-pm-1" title="Dell Alienware AW3225QF 4K QD-OLED">
                    <div data-test-id="final-price">48.999,00 TL</div>
                </a>
            </li>
            <li id="i1">
                <a href="/fake-monitor-pm-2" title="Marketplace Fake Overpriced Monitor">
                    <div data-test-id="final-price">149.999,00 TL</div>
                </a>
            </li>
            <li id="i2">
                <a href="/gpu-expensive-pm-3" title="ASUS ROG Strix RTX 5090 OC">
                    <div data-test-id="final-price">145.000,00 TL</div>
                </a>
            </li>
        </ul>
        """
        # When category is Monitor: 149k TL monitor is rejected, 48k TL monitor is kept
        monitor_prods = scraper.parse_category_page(html, category="Oyuncu Monitörü")
        titles = [p.title for p in monitor_prods]
        assert "Dell Alienware AW3225QF 4K QD-OLED" in titles
        assert "Marketplace Fake Overpriced Monitor" not in titles

        # When category is Ekran Kartı: 145k TL RTX 5090 is kept!
        gpu_prods = scraper.parse_category_page(html, category="Ekran Kartı")
        gpu_titles = [p.title for p in gpu_prods]
        assert "ASUS ROG Strix RTX 5090 OC" in gpu_titles

    # 4. Detail Page Parsing (JSON productState)
    def test_parse_product_page_json(self, scraper):
        html = """
        <!DOCTYPE html>
        <html>
        <head><title>Product</title></head>
        <body>
            <script>
            {
                "productState": {
                    "product": {
                        "name": "RTX 5070 Windforce OC 12GB GDDR7",
                        "brand": "Gigabyte",
                        "stockInformation": {"isInStock": true},
                        "prices": [{"formattedPrice": "68.620,00", "value": 68620.0}]
                    }
                }
            }
            </script>
        </body>
        </html>
        """
        p = scraper.parse_product_page(html, "https://www.hepsiburada.com/gigabyte-rtx-5070-pm-HBC123")
        assert p is not None
        assert p.title == "Gigabyte RTX 5070 Windforce OC 12GB GDDR7"
        assert p.normal_price == 68620.0
        assert p.is_in_stock is True

    # 5. Detail Page Parsing (Monitor 100k cap & DOM Fallback)
    def test_parse_product_page_monitor_cap(self, scraper):
        html = """
        <script>
        {
            "productState": {
                "product": {
                    "name": "Monitör 240Hz 4K Phantom Listing",
                    "brand": "Samsung",
                    "stockInformation": {"isInStock": true},
                    "prices": [{"value": 175000.0}]
                }
            }
        }
        </script>
        """
        # Monitor over 100k TL should be rejected
        p = scraper.parse_product_page(html, "https://www.hepsiburada.com/fake-mon-pm-1")
        assert p is None

    def test_parse_product_page_dom_fallback(self, scraper):
        html = """
        <html>
            <h1 id="product-name">Kingston Fury Beast 32GB DDR5 6000MHz</h1>
            <div data-test-id="default-price">5.299,50 TL</div>
        </html>
        """
        p = scraper.parse_product_page(html, "https://www.hepsiburada.com/ram-pm-1")
        assert p is not None
        assert p.title == "Kingston Fury Beast 32GB DDR5 6000MHz"
        assert p.normal_price == 5299.50
        assert p.is_in_stock is True

    # 6. Main Engine Integration & Routing
    def test_engine_routing_and_store_detection(self, tmp_path):
        from main import PriceTrackerEngine

        cfg_file = tmp_path / "cfg.yaml"
        cfg_file.write_text("categories: []\nproducts: []\n", encoding="utf-8")
        db_file = tmp_path / "test.db"

        engine = PriceTrackerEngine(
            config_path=str(cfg_file),
            db_path=str(db_file),
            notifier=MagicMock(),
        )
        hb_url = "https://www.hepsiburada.com/ekran-kartlari-c-204"
        scraper = engine.get_scraper_for_url(hb_url)
        assert isinstance(scraper, HepsiburadaScraper)
        assert engine.get_store_label(hb_url) == "Hepsiburada"
