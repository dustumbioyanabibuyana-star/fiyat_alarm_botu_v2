import pytest
from unittest.mock import MagicMock
from fiyat_alarm_botu.scrapers.hepsiburada import HepsiburadaScraper
from fiyat_alarm_botu.scrapers.amazon import AmazonScraper
from fiyat_alarm_botu.database import Database
from fiyat_alarm_botu.notifier import TelegramNotifier


class TestSellerDetectionAndBadges:
    """Tests seller/merchant detection for marketplace and official retailer listings."""

    def test_hepsiburada_seller_extraction_official(self):
        scraper = HepsiburadaScraper()
        html = """
        <html>
        <script>
        window.__PRODUCT_DETAIL_APP_INITIAL_STATE__ = {
            "productState": {
                "product": {
                    "name": "RTX 5080 ROG STRIX",
                    "brand": "Asus",
                    "merchantName": "Hepsiburada",
                    "prices": [{"value": 85000.0}],
                    "isInStock": true
                }
            }
        };
        </script>
        </html>
        """
        prod = scraper.parse_product_page(html, "https://www.hepsiburada.com/item-test")
        assert prod is not None
        assert prod.seller == "Hepsiburada"

    def test_hepsiburada_seller_extraction_marketplace(self):
        scraper = HepsiburadaScraper()
        html = """
        <html>
        <script>
        window.__PRODUCT_DETAIL_APP_INITIAL_STATE__ = {
            "productState": {
                "product": {
                    "name": "RTX 5080 Gaming Trio",
                    "brand": "MSI",
                    "merchantName": "Apollo Trend Shop",
                    "prices": [{"value": 82000.0}],
                    "isInStock": true
                }
            }
        };
        </script>
        </html>
        """
        prod = scraper.parse_product_page(html, "https://www.hepsiburada.com/item-test-2")
        assert prod is not None
        assert prod.seller == "Apollo Trend Shop"

    def test_amazon_seller_extraction(self):
        scraper = AmazonScraper()
        html = """
        <div id="ppd">
            <span id="productTitle">PNY GeForce RTX 5060 8GB</span>
            <div id="corePriceDisplay_desktop_feature_div">
                <span class="a-price"><span class="a-offscreen">42.803,00 TL</span></span>
            </div>
            <div id="sellerProfileTriggerId">DFS Bilgisayar</div>
        </div>
        """
        prod = scraper.parse_product_page(html, "https://www.amazon.com.tr/dp/B0G39NMSX9")
        assert prod is not None
        assert prod.seller == "DFS Bilgisayar"

    def test_database_seller_persistence(self, tmp_path):
        db_file = str(tmp_path / "test_seller.db")
        db = Database(db_file)
        db.init_db()

        # Insert product with seller
        row, is_new, _ = db.upsert_product(
            url="https://www.hepsiburada.com/item-gpu",
            title="Asus RTX 5080",
            store="Hepsiburada",
            normal_price=80000.0,
            seller="Hepsiburada",
        )
        assert is_new is True
        assert row.get("seller") == "Hepsiburada"

        saved = db.get_product_by_url("https://www.hepsiburada.com/item-gpu")
        assert saved["seller"] == "Hepsiburada"

    def test_notifier_seller_badges(self):
        notifier = TelegramNotifier(bot_token="test:token", chat_id="12345")

        # 1. Hepsiburada Official
        badge_hb_off = notifier._format_seller_badge("Hepsiburada", "Hepsiburada")
        assert "Resmi Satıcı" in badge_hb_off
        assert "✅" in badge_hb_off

        # 2. Hepsiburada Marketplace
        badge_hb_mp = notifier._format_seller_badge("Hepsiburada", "Apollo Trend Shop")
        assert "Pazaryeri Satıcısı" in badge_hb_mp
        assert "Apollo Trend Shop" in badge_hb_mp

        # 3. Amazon Official
        badge_amz_off = notifier._format_seller_badge("Amazon", "Amazon.com.tr")
        assert "Resmi Satıcı" in badge_amz_off

        # 4. Amazon Marketplace
        badge_amz_mp = notifier._format_seller_badge("Amazon", "DFS Bilgisayar")
        assert "Pazaryeri Satıcısı" in badge_amz_mp
        assert "DFS Bilgisayar" in badge_amz_mp

        # 5. Check format_price_drop_message output
        prod_data = {
            "title": "MSI RTX 5070",
            "url": "https://www.hepsiburada.com/msi-5070",
            "store": "Hepsiburada",
            "seller": "BETA PLUS",
            "category": "Ekran Kartı",
        }
        msg = notifier.format_price_drop_message(
            product=prod_data,
            old_price=45000.0,
            new_price=39000.0,
        )
        assert "Satıcı:</b> BETA PLUS (Pazaryeri Satıcısı)" in msg
