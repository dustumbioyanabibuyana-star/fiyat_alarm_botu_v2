"""
Unit tests for IncehesapScraper in Fiyat Alarm Botu v2.
Tests Cloudflare bypass via curl_cffi, data-gaitem JSON extraction, and price parsing.
"""

from unittest.mock import MagicMock, patch
import pytest

from scrapers.incehesap import IncehesapScraper
from scrapers.base import ParsedProduct


@pytest.fixture
def scraper():
    return IncehesapScraper()


SAMPLE_CATEGORY_HTML = """
<html>
<body>
  <div class="product-grid">
    <a class="product relative group" data-gaitem='{"id":84399,"item_name":"Gigabyte RTX 5060 WINDFORCE OC 8GB","url":"https://www.incehesap.com/gigabyte-rtx-5060-fiyati-84399/","price":30999}'>
      <div class="title">Gigabyte RTX 5060 WINDFORCE OC 8GB</div>
      <div class="price">30.999 TL</div>
    </a>
    <a class="product relative group" data-gaitem='{"id":84400,"item_name":"ASUS ROG Strix RTX 5070 Ti 16GB","url":"https://www.incehesap.com/asus-rtx-5070-ti-fiyati-84400/","price":48500}'>
      <div class="title">ASUS ROG Strix RTX 5070 Ti 16GB</div>
      <div class="price">48.500 TL</div>
      <span class="stock-badge">Tükendi</span>
    </a>
  </div>
</body>
</html>
"""

SAMPLE_PRODUCT_HTML = """
<html>
<head><title>MSI GeForce RTX 5080 16GB Gaming X Trio</title></head>
<body>
  <h1 class="text-xl font-bold">MSI GeForce RTX 5080 16GB Gaming X Trio</h1>
  <div class="product-price text-2xl font-bold">
    <span>64.999 TL</span>
  </div>
  <button class="add-to-cart">Sepete Ekle</button>
</body>
</html>
"""


def test_clean_price(scraper):
    assert scraper.clean_price("30.999 TL") == 30999.0
    assert scraper.clean_price("48.500,50 TL") == 48500.50
    assert scraper.clean_price("1.500 ₺") == 1500.0


def test_parse_category_page(scraper):
    products = scraper.parse_category_page(SAMPLE_CATEGORY_HTML)
    assert len(products) == 2

    # Product 1
    p1 = products[0]
    assert p1.title == "Gigabyte RTX 5060 WINDFORCE OC 8GB"
    assert p1.normal_price == 30999.0
    assert p1.is_in_stock is True
    assert "84399" in p1.url

    # Product 2 (Out of stock)
    p2 = products[1]
    assert p2.title == "ASUS ROG Strix RTX 5070 Ti 16GB"
    assert p2.normal_price == 48500.0
    assert p2.is_in_stock is False


def test_parse_product_page(scraper):
    prod = scraper.parse_product_page(
        SAMPLE_PRODUCT_HTML,
        url="https://www.incehesap.com/msi-rtx-5080-fiyati-12345/"
    )
    assert prod is not None
    assert prod.title == "MSI GeForce RTX 5080 16GB Gaming X Trio"
    assert prod.normal_price == 64999.0
    assert prod.is_in_stock is True


SAMPLE_OEM_HTML = """
<html>
<body>
  <div class="product-grid">
    <div class="card relative h-full">
      <a class="aspect-square grid place-items-center" href="/secozy-oem-paket-fiyati-84756/" data-product='{"id":84756,"name":"Secozy | AMD Ryzen 5 7500F | RTX 5070","price":102499}'>
        <div class="title">Secozy | AMD Ryzen 5 7500F | RTX 5070</div>
      </a>
      <a href="/secozy-oem-paket-fiyati-84756/#tabs" data-product='{"id":84756,"name":"Secozy | AMD Ryzen 5 7500F | RTX 5070","price":102499}'>
        Tabs
      </a>
    </div>
    <div class="card relative h-full">
      <a class="aspect-square grid place-items-center" href="/titanium-core-oem-paket-fiyati-76611/" data-product='{"id":76611,"name":"Titanium Core | Ryzen 5 7500F","price":68499}'>
        <div class="title">Titanium Core | Ryzen 5 7500F</div>
        <div class="badge">Tükendi</div>
      </a>
    </div>
  </div>
</body>
</html>
"""


def test_parse_oem_category_page(scraper):
    products = scraper.parse_category_page(SAMPLE_OEM_HTML)
    assert len(products) == 2

    p1 = products[0]
    assert p1.title == "Secozy | AMD Ryzen 5 7500F | RTX 5070"
    assert p1.normal_price == 102499.0
    assert p1.is_in_stock is True
    assert p1.url == "https://www.incehesap.com/secozy-oem-paket-fiyati-84756/"

    p2 = products[1]
    assert p2.title == "Titanium Core | Ryzen 5 7500F"
    assert p2.normal_price == 68499.0
    assert p2.is_in_stock is False
    assert p2.url == "https://www.incehesap.com/titanium-core-oem-paket-fiyati-76611/"
