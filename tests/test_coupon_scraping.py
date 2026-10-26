import pytest
from bs4 import BeautifulSoup
from scrapers.hepsiburada import HepsiburadaScraper
from scrapers.amazon import AmazonScraper
from scrapers.vatan import VatanScraper


def test_hepsiburada_category_coupon_badge_parsing():
    scraper = HepsiburadaScraper()
    sample_html = """
    <ul>
      <li id="i0">
        <a href="/asus-rog-monitor-p-HBCV001" title="ASUS ROG Swift OLED PG27AQDM 27 240Hz 0.03ms"></a>
        <div class="priceAreaRoot">
          <span data-test-id="final-price">35.000,00 TL</span>
        </div>
        <div class="badgeContainer">
          <span class="campaignRoot">Sepette 3.000 TL İndirim</span>
        </div>
      </li>
    </ul>
    """
    products = scraper.parse_category_page(sample_html, category="Oyuncu Monitörü")
    assert len(products) == 1
    prod = products[0]
    assert prod.normal_price == 35000.0
    assert prod.coupon_discount == 3000.0
    assert "Sepette 3.000 TL İndirim" in (prod.coupon_description or "")
    assert prod.effective_price == 32000.0


def test_hepsiburada_category_percent_coupon_parsing():
    scraper = HepsiburadaScraper()
    sample_html = """
    <ul>
      <li id="i0">
        <a href="/rtx-5080-p-HBCV002" title="GIGABYTE GeForce RTX 5080 Gaming OC 16GB"></a>
        <div class="priceAreaRoot">
          <span data-test-id="final-price">50.000,00 TL</span>
        </div>
        <div class="badgeContainer">
          <span class="campaignRoot">Sepette %10 İndirim</span>
        </div>
      </li>
    </ul>
    """
    products = scraper.parse_category_page(sample_html, category="Ekran Kartı")
    assert len(products) == 1
    prod = products[0]
    assert prod.normal_price == 50000.0
    # 10% of 50000 = 5000
    assert prod.coupon_discount == 5000.0
    assert prod.effective_price == 45000.0


def test_hepsiburada_product_page_coupon_parsing():
    scraper = HepsiburadaScraper()
    sample_html = """
    <html>
      <head>
        <title>AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz İşlemci</title>
        <script id="initialState" type="application/json">
        {
          "product": {
            "name": "AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz İşlemci",
            "isSalable": true,
            "prices": [{"value": 15000.0}],
            "claimableCoupons": [{"name": "1.000 TL Kupon", "discountAmount": 1000.0}]
          }
        }
        </script>
      </head>
      <body>
        <div class="couponSection">
          <button class="couponBtn">Kuponu Uygula: 1.000 TL İndirim</button>
        </div>
      </body>
    </html>
    """
    prod = scraper.parse_product_page(sample_html, url="https://www.hepsiburada.com/amd-ryzen-7-7800x3d-pm-123")
    assert prod is not None
    assert prod.normal_price == 15000.0
    assert prod.coupon_discount == 1000.0
    assert prod.effective_price == 14000.0


def test_amazon_product_page_coupon_parsing():
    scraper = AmazonScraper()
    sample_html = """
    <html>
      <body>
        <span id="productTitle">MSI GeForce RTX 5070 Ti 16GB GDDR7 Ekran Kartı</span>
        <span class="a-price-whole">38.999<span class="a-price-decimal">,</span></span>
        <span class="a-price-fraction">00</span>
        <div id="couponBadge" class="a-section">
          <label>Kuponu uygula: <strong>2.000 TL</strong> kupon tasarrufu yapın</label>
        </div>
      </body>
    </html>
    """
    prod = scraper.parse_product_page(sample_html, url="https://www.amazon.com.tr/dp/B0DZD6QV9L")
    assert prod is not None
    assert prod.normal_price == 38999.0
    assert prod.coupon_discount == 2000.0
    assert prod.effective_price == 36999.0


def test_vatan_basket_coupon_parsing():
    scraper = VatanScraper()
    sample_html = """
    <div class="product-list product-list--list-page">
      <div class="product-list__content">
        <a href="/amd-ryzen-7-7800x-3d-islemci.html" class="product-list__link">
          <div class="product-list__product-name">AMD Ryzen 7 7800X3D İşlemci</div>
        </a>
        <span class="product-list__price">14.000</span>
        <div class="product-list__campaign">
          <span class="basket-discount">Sepette %10 İndirim</span>
        </div>
      </div>
    </div>
    """
    products = scraper.parse_category_page(sample_html)
    assert len(products) == 1
    prod = products[0]
    assert prod.normal_price == 14000.0
    assert prod.campaign_price == 12600.0
    assert prod.effective_price == 12600.0
