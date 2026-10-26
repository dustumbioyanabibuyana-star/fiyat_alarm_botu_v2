"""
Unit tests for new retail store scrapers: Gaming.gen.tr, Tebilon, and Sinerji Bilgisayar.
Tests clean_price, parse_category_page, and parse_product_page for each store.
"""

import pytest
from scrapers.base import ParsedProduct
from scrapers.gaming_gen import GamingGenScraper
from scrapers.tebilon import TebilonScraper
from scrapers.sinerji import SinerjiScraper


# =============================================================================
# GAMING.GEN.TR TESTS
# =============================================================================

class TestGamingGenScraper:
    @pytest.fixture
    def scraper(self):
        return GamingGenScraper()

    def test_clean_price(self, scraper):
        assert scraper.clean_price("18.499,00 TL") == 18499.0
        assert scraper.clean_price("35.999 TL") == 35999.0
        assert scraper.clean_price("1.250,50 ₺") == 1250.50
        assert scraper.clean_price(" 899,90 TL ") == 899.90

    def test_parse_category_page(self, scraper):
        html = """
        <ul class="products columns-4">
            <li class="product type-product status-publish has-post-thumbnail product_cat-hazir-sistemler">
                <a href="https://www.gaming.gen.tr/urun/12345/blade-7500f/" class="woocommerce-LoopProduct-link">
                    <h3 class="woocommerce-loop-product__title">BLADE-7500F / AMD Ryzen 5 7500F / ASUS Radeon RX 7700 XT 12GB</h3>
                    <span class="price">
                        <del><span class="woocommerce-Price-amount">38.999,00&nbsp;TL</span></del>
                        <ins><span class="woocommerce-Price-amount">34.999,00&nbsp;TL</span></ins>
                    </span>
                </a>
            </li>
            <li class="product type-product status-publish outofstock product_cat-ekran-karti">
                <a href="https://www.gaming.gen.tr/urun/67890/asus-rtx-4070-ti/" class="woocommerce-LoopProduct-link">
                    <h3 class="woocommerce-loop-product__title">ASUS TUF Gaming GeForce RTX 4070 Ti SUPER 16GB</h3>
                    <span class="price">
                        <span class="woocommerce-Price-amount">45.000,00&nbsp;TL</span>
                    </span>
                    <span class="stock out-of-stock">Tükendi</span>
                </a>
            </li>
        </ul>
        """
        products = scraper.parse_category_page(html)
        assert len(products) == 2

        p1 = products[0]
        assert p1.title == "BLADE-7500F / AMD Ryzen 5 7500F / ASUS Radeon RX 7700 XT 12GB"
        assert p1.url == "https://www.gaming.gen.tr/urun/12345/blade-7500f/"
        assert p1.normal_price == 38999.0
        assert p1.campaign_price == 34999.0
        assert p1.effective_price == 34999.0
        assert p1.is_in_stock is True

        p2 = products[1]
        assert "RTX 4070 Ti SUPER" in p2.title
        assert p2.normal_price == 45000.0
        assert p2.is_in_stock is False

    def test_parse_product_page(self, scraper):
        html = """
        <div class="product type-product single-product">
            <h1 class="product_title entry-title">ZOTAC GAMING GeForce RTX 5080 16GB Solid</h1>
            <p class="price">
                <del><span class="woocommerce-Price-amount">52.999,00&nbsp;TL</span></del>
                <ins><span class="woocommerce-Price-amount">48.499,00&nbsp;TL</span></ins>
            </p>
            <form class="cart">
                <button type="submit" name="add-to-cart" class="single_add_to_cart_button button alt">Sepete Ekle</button>
            </form>
        </div>
        """
        parsed = scraper.parse_product_page(html, "https://www.gaming.gen.tr/urun/5080-zotac/")
        assert parsed is not None
        assert parsed.title == "ZOTAC GAMING GeForce RTX 5080 16GB Solid"
        assert parsed.normal_price == 52999.0
        assert parsed.campaign_price == 48499.0
        assert parsed.is_in_stock is True


# =============================================================================
# TEBILON TESTS
# =============================================================================

class TestTebilonScraper:
    @pytest.fixture
    def scraper(self):
        return TebilonScraper()

    def test_clean_price(self, scraper):
        assert scraper.clean_price("24.999,00 TL") == 24999.0
        assert scraper.clean_price("15.000 TL") == 15000.0
        assert scraper.clean_price("850,25 TL") == 850.25

    def test_parse_category_page(self, scraper):
        html = """
        <div class="product-list">
            <div class="productItem" data-product-id="101">
                <div class="product-title">
                    <a href="/amd-ryzen-7-7800x3d-islemci/" class="product-detail-link">AMD Ryzen 7 7800X3D 4.2GHz 96MB AM5 Tray</a>
                </div>
                <div class="price-container">
                    <span class="oldPrice">18.500,00 TL</span>
                    <span class="currentPrice">16.299,00 TL</span>
                </div>
                <div class="basket-discount">Sepette %5 İndirim</div>
            </div>
            <div class="productItem out-of-stock" data-product-id="102" data-stock="0">
                <div class="product-title">
                    <a href="/gigabyte-rtx-5090/" class="product-detail-link">Gigabyte AORUS GeForce RTX 5090 32GB</a>
                </div>
                <div class="price-container">
                    <span class="currentPrice">110.000,00 TL</span>
                </div>
                <span class="stock-badge">Tükendi</span>
            </div>
        </div>
        """
        products = scraper.parse_category_page(html)
        assert len(products) == 2

        p1 = products[0]
        assert "7800X3D" in p1.title
        assert p1.url == "https://www.tebilon.com/amd-ryzen-7-7800x3d-islemci/"
        assert p1.normal_price == 18500.0
        assert p1.campaign_price == 16299.0
        assert p1.is_in_stock is True

        p2 = products[1]
        assert "RTX 5090" in p2.title
        assert p2.normal_price == 110000.0
        assert p2.is_in_stock is False

    def test_parse_product_page(self, scraper):
        html = """
        <div class="product-detail">
            <h1 class="product-title">MSI MAG 274QRF QD E2 27 inç 180Hz 1ms 2K WQHD IPS Monitör</h1>
            <div class="product-price">
                <span class="product-price-old">13.999,00 TL</span>
                <span class="product-price-current">11.499,00 TL</span>
            </div>
            <button class="btn-add-to-cart">Sepete Ekle</button>
        </div>
        """
        parsed = scraper.parse_product_page(html, "https://www.tebilon.com/msi-mag-274qrf-qd-e2/")
        assert parsed is not None
        assert "MSI MAG 274QRF" in parsed.title
        assert parsed.normal_price == 13999.0
        assert parsed.campaign_price == 11499.0
        assert parsed.is_in_stock is True


# =============================================================================
# SINERJI TESTS
# =============================================================================

class TestSinerjiScraper:
    @pytest.fixture
    def scraper(self):
        return SinerjiScraper()

    def test_clean_price(self, scraper):
        assert scraper.clean_price("42.500,00 TL") == 42500.0
        assert scraper.clean_price("8.999 TL") == 8999.0
        assert scraper.clean_price(" 14.299,50 TL ") == 14299.50

    def test_parse_category_page(self, scraper):
        html = """
        <div class="product-grid">
            <article class="product-box">
                <a href="/sinerji-vok-gaming-v1-hazir-sistem-p-48200" class="product-link">
                    <h3 class="product-title">Sinerji VOK Gaming V1 Ryzen 5 7600 16GB 1TB NVMe RTX 4060 Ti</h3>
                </a>
                <div class="price-wrapper">
                    <span class="old-price">32.999,00 TL</span>
                    <span class="price">28.499,00 TL</span>
                </div>
            </article>
            <article class="product-box out-of-stock">
                <a href="/asus-rog-swift-oled-pg27aqdp-p-51000" class="product-link">
                    <h3 class="product-title">ASUS ROG Swift OLED PG27AQDP 26.5 inç 480Hz 0.03ms QHD Gaming Monitör</h3>
                </a>
                <div class="price-wrapper">
                    <span class="price">49.999,00 TL</span>
                </div>
                <div class="badge-out">Tükendi</div>
            </article>
        </div>
        """
        products = scraper.parse_category_page(html)
        assert len(products) == 2

        p1 = products[0]
        assert "Sinerji VOK Gaming" in p1.title
        assert p1.url == "https://www.sinerji.gen.tr/sinerji-vok-gaming-v1-hazir-sistem-p-48200"
        assert p1.normal_price == 32999.0
        assert p1.campaign_price == 28499.0
        assert p1.is_in_stock is True

        p2 = products[1]
        assert "ASUS ROG Swift" in p2.title
        assert p2.normal_price == 49999.0
        assert p2.is_in_stock is False

    def test_parse_product_page(self, scraper):
        html = """
        <div class="product-detail-container">
            <h1 class="product-name">Corsair Vengeance RGB 32GB (2x16GB) 6000MHz CL30 DDR5 Ram</h1>
            <div class="price-box">
                <span class="old-price">5.699,00 TL</span>
                <span class="price">4.999,00 TL</span>
            </div>
            <button class="btn-cart">Sepete Ekle</button>
        </div>
        """
        parsed = scraper.parse_product_page(html, "https://www.sinerji.gen.tr/corsair-vengeance-rgb-32gb-ram-p-45123")
        assert parsed is not None
        assert "Corsair Vengeance" in parsed.title
        assert parsed.normal_price == 5699.0
        assert parsed.campaign_price == 4999.0
        assert parsed.is_in_stock is True


# =============================================================================
# INTEGRATION & ROUTING TESTS
# =============================================================================

from main import PriceTrackerEngine
from telegram_bot import TelegramBotService


class TestScraperRoutingAndDomains:
    @pytest.fixture
    def engine(self, tmp_path):
        db_path = str(tmp_path / "routing_test.db")
        cfg_path = str(tmp_path / "routing_cfg.yaml")
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("target_alerts: []\ncategories: []\nproducts: []\n")
        return PriceTrackerEngine(config_path=cfg_path, db_path=db_path)

    def test_routing_to_new_scrapers(self, engine):
        assert isinstance(engine.get_scraper_for_url("https://www.gaming.gen.tr/urun/123/test"), GamingGenScraper)
        assert isinstance(engine.get_scraper_for_url("https://www.tebilon.com/urun-detay-100/"), TebilonScraper)
        assert isinstance(engine.get_scraper_for_url("https://www.sinerji.gen.tr/urun-p-500/"), SinerjiScraper)

    def test_store_labels(self):
        assert PriceTrackerEngine.get_store_label("https://www.gaming.gen.tr/urun/123") == "Gaming.gen.tr"
        assert PriceTrackerEngine.get_store_label("https://www.tebilon.com/gpu") == "Tebilon"
        assert PriceTrackerEngine.get_store_label("https://www.sinerji.gen.tr/cpu") == "Sinerji"
        assert PriceTrackerEngine.get_store_label("https://www.itopya.com/ram") == "İtopya"

    def test_supported_domains_contain_new_stores(self):
        domains = TelegramBotService.SUPPORTED_DOMAINS
        assert "gaming.gen.tr" in domains
        assert "tebilon.com" in domains
        assert "sinerji.gen.tr" in domains
        assert "itopya.com" in domains
