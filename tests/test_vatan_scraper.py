"""
Unit tests for Vatan Bilgisayar Scraper Module.
Tests clean_price parsing, night campaign card extraction, category page extraction (24 items),
out-of-stock detection, and single product page parsing.
"""

import os
from unittest.mock import MagicMock, patch
import pytest

from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct
from fiyat_alarm_botu.scrapers.vatan import VatanScraper


@pytest.fixture
def fixtures_dir():
    return os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture
def night_camp_card_html(fixtures_dir):
    with open(os.path.join(fixtures_dir, "vatan_night_camp_card.html"), "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def category_page_html(fixtures_dir):
    with open(os.path.join(fixtures_dir, "vatan_category_page.html"), "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def product_detail_html(fixtures_dir):
    with open(os.path.join(fixtures_dir, "vatan_product_detail.html"), "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def scraper():
    return VatanScraper()


class TestCleanPrice:
    """Tests for price string normalizer and cleaner."""

    def test_parsed_product_effective_price_property(self):
        p1 = ParsedProduct(url="https://vatan.com/p1", title="RAM", normal_price=5000.0)
        assert p1.effective_price == 5000.0

        p2 = ParsedProduct(url="https://vatan.com/p2", title="GPU", normal_price=5000.0, campaign_price=4500.0)
        assert p2.effective_price == 4500.0

        p3 = ParsedProduct(url="https://vatan.com/p3", title="CPU", normal_price=5000.0, campaign_price=0.0)
        assert p3.effective_price == 5000.0

    def test_clean_price_with_currency_and_dots(self, scraper):
        assert scraper.clean_price("65.472 TL") == 65472.0

    def test_clean_price_with_thousands_dot_only(self, scraper):
        assert scraper.clean_price("62.198") == 62198.0

    def test_clean_price_with_thousands_dot_and_decimal_comma(self, scraper):
        assert scraper.clean_price("1.299,50 TL") == 1299.50

    def test_clean_price_with_comma_decimal_only(self, scraper):
        assert scraper.clean_price("499,90 TL") == 499.90

    def test_clean_price_with_plain_integer(self, scraper):
        assert scraper.clean_price("350 TL") == 350.0
        assert scraper.clean_price("350") == 350.0

    def test_clean_price_with_whitespace_and_newlines(self, scraper):
        assert scraper.clean_price(" \n  65.472 TL \t ") == 65472.0

    def test_clean_price_invalid_raises_value_error(self, scraper):
        with pytest.raises(ValueError):
            scraper.clean_price("Tükendi")
        with pytest.raises(ValueError):
            scraper.clean_price("")


class TestNightCampaignParsing:
    """Tests parsing night-specific campaign discounts from Vatan DOM snippet."""

    def test_parse_night_campaign_single_card(self, scraper, night_camp_card_html):
        products = scraper.parse_category_page(night_camp_card_html)
        assert len(products) == 1
        product = products[0]

        assert isinstance(product, ParsedProduct)
        assert product.url == "https://www.vatanbilgisayar.com/msi-rtx-5060.html"
        assert product.title == "INTEL I5 14600KF - RTX 5060 - H610M"
        assert product.normal_price == 65472.0
        assert product.campaign_price == 62198.0
        assert product.campaign_name == "🌙 Gece'ye özel Sepette"
        assert product.is_in_stock is True


class TestCategoryPageParsing:
    """Tests parsing category page containing 24 products with varied cards."""

    def test_parse_category_page_extracts_all_24_products(self, scraper, category_page_html):
        products = scraper.parse_category_page(category_page_html)
        assert len(products) == 24

        # Check every item has required fields
        for p in products:
            assert isinstance(p, ParsedProduct)
            assert p.url.startswith("https://www.vatanbilgisayar.com/")
            assert len(p.title) > 0
            assert p.normal_price > 0

    def test_parse_category_night_special_item(self, scraper, category_page_html):
        products = scraper.parse_category_page(category_page_html)
        night_item = next(p for p in products if "RTX 5060" in p.title)

        assert night_item.normal_price == 65472.0
        assert night_item.campaign_price == 62198.0
        assert night_item.campaign_name == "🌙 Gece'ye özel Sepette"
        assert night_item.is_in_stock is True

    def test_parse_category_standard_basket_campaign(self, scraper, category_page_html):
        products = scraper.parse_category_page(category_page_html)
        basket_item = next(p for p in products if "Kingston Fury Beast" in p.title)

        assert basket_item.normal_price == 4599.0
        assert basket_item.campaign_price == 4199.0
        assert basket_item.campaign_name == "Web'e Özel Sepette"
        assert basket_item.is_in_stock is True

    def test_parse_category_out_of_stock_item(self, scraper, category_page_html):
        products = scraper.parse_category_page(category_page_html)
        out_of_stock_item = next(p for p in products if "RTX 4090" in p.title)

        assert out_of_stock_item.is_in_stock is False
        assert out_of_stock_item.normal_price == 74999.0

    def test_relative_urls_resolved_to_absolute(self, scraper, category_page_html):
        products = scraper.parse_category_page(category_page_html)
        ssd_item = next(p for p in products if "Samsung 990 PRO" in p.title)
        assert ssd_item.url == "https://www.vatanbilgisayar.com/samsung-990-pro-2tb-nvme-m2-ssd.html"


class TestProductDetailPageParsing:
    """Tests parsing individual product page HTML."""

    def test_parse_product_page_success(self, scraper, product_detail_html):
        test_url = "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x-3d.html"
        product = scraper.parse_product_page(product_detail_html, test_url)

        assert product is not None
        assert isinstance(product, ParsedProduct)
        assert product.url == test_url
        assert "AMD Ryzen 7 7800X3D" in product.title
        assert product.normal_price == 18499.0
        assert product.campaign_price == 17499.0
        assert product.campaign_name == "🌙 Gece'ye özel Sepette"
        assert product.is_in_stock is True

    def test_parse_product_page_empty_or_invalid_returns_none(self, scraper):
        assert scraper.parse_product_page("", "https://www.vatanbilgisayar.com/invalid") is None
        assert scraper.parse_product_page("<html><body><div>Page Not Found 404</div></body></html>", "https://www.vatanbilgisayar.com/404") is None


class TestFetchHtml:
    """Tests HTTP fetching mechanism and custom realistic headers."""

    @patch("requests.Session.get")
    def test_fetch_html_sends_user_agent_and_returns_text(self, mock_get, scraper):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<html><body>Hello Vatan</body></html>"
        mock_get.return_value = mock_response

        html = scraper.fetch_html("https://www.vatanbilgisayar.com/test.html")
        assert "Hello Vatan" in html
        mock_get.assert_called_once()
        args, kwargs = mock_get.call_args
        headers = kwargs.get("headers", {})
        assert "User-Agent" in headers
        assert "Mozilla" in headers["User-Agent"]
