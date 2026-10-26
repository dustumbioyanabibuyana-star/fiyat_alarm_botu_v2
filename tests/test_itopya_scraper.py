"""
Unit tests for ItopyaScraper in Fiyat Alarm Botu v2.
"""

from unittest.mock import MagicMock
import pytest

try:
    from scrapers.itopya import ItopyaScraper
    from scrapers.base import ParsedProduct
except ImportError:
    from fiyat_alarm_botu.scrapers.itopya import ItopyaScraper
    from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def scraper():
    return ItopyaScraper()


SAMPLE_CATEGORY_HTML = """
<html>
<body>
  <span class="filter-text">794 ürün bulundu</span>
  <div class="product-grid">
    <!-- Card 1: In stock OEM Package -->
    <div class="product" data-urun-id="35735">
      <div class="product-image">
        <a class="image" href="/kuark-spectra-oem_h35735"></a>
      </div>
      <h1><a href="/kuark-spectra-oem_h35735">KUARK-SPECTRA</a></h1>
      <h2 class="eseoContainer">KUARK-SPECTRA / INTEL Core Ultra 7 270K / MSI RTX 5080 / 32GB DDR5 / 1TB SSD</h2>
      <div class="price-container">
        <span class="product-price">
          <strong>209.186,27 <abbr class="unit">TL</abbr></strong>
        </span>
      </div>
    </div>

    <!-- Card 2: Out of stock (empty price) -->
    <div class="product" data-urun-id="35660">
      <div class="product-image">
        <a class="image" href="/it-mgz-4-oem_h35660"></a>
      </div>
      <h1><a href="/it-mgz-4-oem_h35660">IT-MGZ 4</a></h1>
      <h2 class="eseoContainer">IT-MGZ 4 / INTEL Core Ultra 5 225F / RTX 5070 / 16GB DDR5 / 500GB SSD</h2>
      <div class="price-container">
        <span class="product-price"></span>
      </div>
    </div>

    <!-- Card 3: Component product with old discount price -->
    <div class="product" data-urun-id="12345">
      <a class="title" href="/gigabyte-rtx-5060_u12345">Gigabyte RTX 5060 EAGLE 8GB</a>
      <span class="old-price">42.500,00 TL</span>
      <span class="product-price">
        <strong>37.999,00 TL</strong>
      </span>
    </div>
  </div>
</body>
</html>
"""

SAMPLE_PRODUCT_HTML = """
<html>
<body>
  <h1>IT-MGZ 4 / INTEL Core Ultra 5 225F / GIGABYTE RTX 5070 12G</h1>
  <strong class="product-details__sidebar_newprice">84.831,09 TL</strong>
  <button class="sepeteEkle">Sepete Ekle</button>
</body>
</html>
"""

SAMPLE_OOS_PRODUCT_HTML = """
<html>
<body>
  <h1>ITOPYA OUT OF STOCK PRODUCT</h1>
  <strong class="product-details__sidebar_newprice">0 TL</strong>
  <button class="btn-detail-price">Gelince Haber Ver</button>
</body>
</html>
"""


def test_clean_price(scraper):
    assert scraper.clean_price("209.186,27 TL") == 209186.27
    assert scraper.clean_price("55.080,00TL") == 55080.0
    assert scraper.clean_price("1.299,50") == 1299.50
    assert scraper.clean_price("999 TL") == 999.0
    assert scraper.clean_price("") == 0.0


def test_get_last_page(scraper):
    html = '<span class="filter-text">794 ürün bulundu</span>'
    assert scraper.get_last_page(html, per_page=20) == 40
    assert scraper.get_last_page("<div>20 ürün bulundu</div>", per_page=20) == 1
    assert scraper.get_last_page("<div>0 ürün bulundu</div>", per_page=20) == 1
    assert scraper.get_last_page("no match") == 1


def test_parse_category_page(scraper):
    products = scraper.parse_category_page(SAMPLE_CATEGORY_HTML)
    assert len(products) == 3

    # Product 1: In stock OEM
    p1 = products[0]
    assert "KUARK-SPECTRA" in p1.title
    assert "MSI RTX 5080" in p1.title
    assert p1.normal_price == 209186.27
    assert p1.is_in_stock is True
    assert p1.url == "https://www.itopya.com/kuark-spectra-oem_h35735"

    # Product 2: Out of stock (empty price)
    p2 = products[1]
    assert "IT-MGZ 4" in p2.title
    assert p2.normal_price == 0.0
    assert p2.is_in_stock is False
    assert p2.url == "https://www.itopya.com/it-mgz-4-oem_h35660"

    # Product 3: Discounted component
    p3 = products[2]
    assert "Gigabyte RTX 5060" in p3.title
    assert p3.normal_price == 42500.0
    assert p3.campaign_price == 37999.0
    assert p3.effective_price == 37999.0
    assert p3.is_in_stock is True


def test_parse_product_page(scraper):
    prod = scraper.parse_product_page(
        SAMPLE_PRODUCT_HTML,
        url="https://www.itopya.com/it-mgz-4_h35660"
    )
    assert prod is not None
    assert "RTX 5070" in prod.title
    assert prod.normal_price == 84831.09
    assert prod.is_in_stock is True


def test_parse_product_page_out_of_stock(scraper):
    prod = scraper.parse_product_page(
        SAMPLE_OOS_PRODUCT_HTML,
        url="https://www.itopya.com/oos-prod"
    )
    assert prod is not None
    assert prod.is_in_stock is False


def test_fetch_html_auto_pagination(scraper):
    mock_session = MagicMock()
    # First response: returns page 1 with 794 products found
    resp1 = MagicMock()
    resp1.text = '<span class="filter-text">794 ürün bulundu</span><div class="product"></div>'
    resp1.raise_for_status = MagicMock()

    # Second response: returns full page with pg=40
    resp2 = MagicMock()
    resp2.text = '<span class="filter-text">794 ürün bulundu</span><div class="product">All 794</div>'
    resp2.raise_for_status = MagicMock()

    mock_session.get.side_effect = [resp1, resp2]
    scraper.session = mock_session

    res = scraper.fetch_html("https://www.itopya.com/oem-paketler")
    assert "All 794" in res
    assert mock_session.get.call_count == 2
    second_url = mock_session.get.call_args_list[1][0][0]
    assert "pg=40" in second_url
