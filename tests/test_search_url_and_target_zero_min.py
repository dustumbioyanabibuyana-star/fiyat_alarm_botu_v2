import pytest
import yaml
from scrapers.amazon import AmazonScraper
from scrapers.base import ParsedProduct
from main import PriceTrackerEngine


def test_amazon_parse_product_page_rejects_search_and_category_urls():
    scraper = AmazonScraper()
    search_html = """
    <html>
        <head><title>Amazon.com.tr : ryzen 7 7800x3d</title></head>
        <body>
            <span class="a-price"><span class="a-offscreen">16.152,04 TL</span></span>
        </body>
    </html>
    """
    # Any /s or /s? URL must be rejected by parse_product_page
    res = scraper.parse_product_page(search_html, url="https://www.amazon.com.tr/s?k=ryzen+7+7800x3d")
    assert res is None

    res2 = scraper.parse_product_page(search_html, url="https://www.amazon.com.tr/s")
    assert res2 is None


def test_target_alert_triggers_on_low_price_glitch(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
telegram:
  bot_token: ""
  chat_id: ""
priority_keywords: []
target_alerts:
  - keyword: "7800x3d"
    min_price: 0
    max_price: 15750
    label: "7800X3D Avı"
categories: []
products: []
    """, encoding="utf-8")
    db_file = tmp_path / "test.db"
    engine = PriceTrackerEngine(config_path=str(config_file), db_path=str(db_file))

    # A 7800X3D listed at 1.000 TL or 1 TL as a price glitch MUST trigger target hit
    parsed = ParsedProduct(
        url="https://www.vatanbilgisayar.com/7800x3d-glitch.html",
        title="AMD Ryzen 7 7800X3D İşlemci",
        normal_price=1000.0,
        is_in_stock=True,
    )
    hit_rules = []
    for rule in engine.target_alerts:
        kw = str(rule.get("keyword", "")).strip().lower()
        max_price = float(rule.get("max_price", 0.0))
        min_price = float(rule.get("min_price", 0.0))
        if min_price > 0 and parsed.effective_price < min_price:
            continue
        if max_price > 0 and parsed.effective_price > max_price:
            continue
        if kw in parsed.title.lower():
            hit_rules.append(rule)

    assert len(hit_rules) == 1
    assert hit_rules[0]["keyword"] == "7800x3d"


def test_config_yaml_has_no_categories_in_products_section():
    from pathlib import Path
    cfg_file = Path(__file__).resolve().parent.parent / "config.yaml"
    with open(cfg_file, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    prod_urls = [p["url"] if isinstance(p, dict) else str(p) for p in cfg.get("products", [])]
    for url in prod_urls:
        assert "/s?" not in url, f"Search URL found in products section: {url}"
        assert not url.endswith("/s"), f"Search URL found in products section: {url}"
        assert "sayfa=" not in url, f"Category pagination found in products section: {url}"
