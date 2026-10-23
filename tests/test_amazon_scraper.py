"""
Unit tests for Amazon Turkey Scraper Module (amazon.py).
Tests price cleaning, URL canonicalization, product page parsing, deal/basis prices, and stock statuses.
"""

import pytest
from unittest.mock import MagicMock, patch
from fiyat_alarm_botu.scrapers.amazon import AmazonScraper
from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def scraper():
    return AmazonScraper()


class TestAmazonCleanPrice:
    def test_clean_price_standard(self, scraper):
        assert scraper.clean_price("15.979,00TL") == 15979.0
        assert scraper.clean_price("22.836,25 TL") == 22836.25
        assert scraper.clean_price("₺15.979,00") == 15979.0
        assert scraper.clean_price("1.299,50 TRY") == 1299.50
        assert scraper.clean_price("499,99") == 499.99
        assert scraper.clean_price("15.979") == 15979.0

    def test_clean_price_invalid(self, scraper):
        with pytest.raises(ValueError):
            scraper.clean_price("")
        with pytest.raises(ValueError):
            scraper.clean_price("Ücretsiz")


class TestAmazonUrlCanonicalization:
    def test_canonicalize_asin_url(self, scraper):
        url1 = "https://www.amazon.com.tr/gp/product/B0CJML6LQZ/ref=ox_sc_act_title_1?smid=A3M8ZDVQYO52H9&psc=1"
        assert scraper.canonicalize_url(url1) == "https://www.amazon.com.tr/dp/B0CJML6LQZ"

        url2 = "https://www.amazon.com.tr/dp/B0DQ86KCP2?ref_=chk_typ_quicklook_seeDetailsToModify"
        assert scraper.canonicalize_url(url2) == "https://www.amazon.com.tr/dp/B0DQ86KCP2"


class TestAmazonProductPageParsing:
    def test_parse_product_page_in_stock(self, scraper):
        html = """
        <html>
        <head><title>Amazon.com.tr: AMD Ryzen 7 7800X3D</title></head>
        <body>
            <span id="productTitle">AMD Ryzen 7 7800X3D 4.20GHz Soket AM5</span>
            <div id="availability"><span>Stokta sadece 5 adet kaldı.</span></div>
            <div id="corePriceDisplay_desktop_feature_div">
                <span class="a-price"><span class="a-offscreen">15.979,00TL</span></span>
            </div>
        </body>
        </html>
        """
        parsed = scraper.parse_product_page(html, "https://www.amazon.com.tr/dp/B0CJML6LQZ")
        assert parsed is not None
        assert parsed.title == "AMD Ryzen 7 7800X3D 4.20GHz Soket AM5"
        assert parsed.normal_price == 15979.0
        assert parsed.campaign_price is None
        assert parsed.is_in_stock is True
        assert parsed.url == "https://www.amazon.com.tr/dp/B0CJML6LQZ"

    def test_parse_product_page_with_deal_discount(self, scraper):
        html = """
        <html>
        <body>
            <span id="productTitle">AMD Ryzen 7 9800X3D TRAY</span>
            <div id="availability"><span>Stokta var</span></div>
            <span class="basisPrice"><span class="a-offscreen">26.000,00 TL</span></span>
            <span class="apexPriceToPay"><span class="a-offscreen">22.836,25 TL</span></span>
        </body>
        </html>
        """
        parsed = scraper.parse_product_page(html, "https://www.amazon.com.tr/dp/B0DQ86KCP2")
        assert parsed is not None
        assert parsed.title == "AMD Ryzen 7 9800X3D TRAY"
        assert parsed.normal_price == 26000.0
        assert parsed.campaign_price == 22836.25
        assert parsed.effective_price == 22836.25
        assert parsed.campaign_name == "Amazon Fırsatı"
        assert parsed.is_in_stock is True

    def test_parse_product_page_out_of_stock(self, scraper):
        html = """
        <html>
        <body>
            <span id="productTitle">Asus ROG Swift OLED PG27AQDM</span>
            <div id="availability"><span>Şu anda mevcut değil.</span></div>
            <div id="outOfStock"></div>
        </body>
        </html>
        """
        parsed = scraper.parse_product_page(html, "https://www.amazon.com.tr/dp/B0OUTOFSTK")
        assert parsed is not None
        assert parsed.title == "Asus ROG Swift OLED PG27AQDM"
        assert parsed.is_in_stock is False
        assert parsed.normal_price == 0.0

    def test_parse_category_page(self, scraper):
        html = """
        <html>
        <body>
            <div data-component-type="s-search-result">
                <h2><a href="/dp/B0CJML6LQZ"><span>AMD Ryzen 7 7800X3D</span></a></h2>
                <span class="a-price"><span class="a-offscreen">15.979,00TL</span></span>
            </div>
            <div data-component-type="s-search-result">
                <h2><a href="/dp/B0DQ86KCP2"><span>AMD Ryzen 7 9800X3D</span></a></h2>
                <span class="a-price"><span class="a-offscreen">22.836,25TL</span></span>
            </div>
        </body>
        </html>
        """
        products = scraper.parse_category_page(html)
        assert len(products) == 2
        assert products[0].title == "AMD Ryzen 7 7800X3D"
        assert products[0].normal_price == 15979.0
        assert products[1].title == "AMD Ryzen 7 9800X3D"
        assert products[1].normal_price == 22836.25
