"""
Amazon Turkey Scraper Module.
Parses product detail pages and search/category listings from amazon.com.tr.
Uses curl_cffi with Chrome TLS impersonation to bypass Amazon anti-bot detection.
Supports price extraction, discount/basis price detection, and stock status checking.
"""

import re
import time
from typing import List, Optional
from urllib.parse import urlparse, urlunparse
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests

try:
    from .base import BaseScraper, ParsedProduct
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct


class AmazonScraper(BaseScraper):
    """Scraper implementation for Amazon Turkey (amazon.com.tr) using curl_cffi."""

    BASE_URL = "https://www.amazon.com.tr"

    def __init__(self, session=None) -> None:
        super().__init__()
        self.cffi_session = cffi_requests.Session(impersonate="chrome124")

    @staticmethod
    def canonicalize_url(url: str) -> str:
        """
        Cleans tracking query parameters and extracts clean canonical Amazon URL.
        e.g. 'https://www.amazon.com.tr/gp/product/B0CJML6LQZ/ref=...?...' -> 'https://www.amazon.com.tr/dp/B0CJML6LQZ'
        """
        asin_match = re.search(r"/(?:dp|product)/([A-Z0-9]{10})", url)
        if asin_match:
            return f"https://www.amazon.com.tr/dp/{asin_match.group(1)}"
        parsed = urlparse(url)
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML from Amazon using curl_cffi Chrome impersonation with automatic retry."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            **(headers or {}),
        }
        last_err = None
        for attempt in range(1, 4):
            try:
                resp = self.cffi_session.get(url, headers=req_headers, timeout=25, verify=False)
                resp.raise_for_status()
                return resp.text
            except Exception as e:
                last_err = e
                if attempt < 3:
                    time.sleep(1.5)
        raise last_err

    def clean_price(self, price_str: str) -> float:
        """
        Cleans and parses a Turkish Amazon price string into float.
        e.g.:
          - '15.979,00TL' -> 15979.0
          - '22.836,25 TL' -> 22836.25
          - '₺15.979,00' -> 15979.0
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        # Match Turkish format with comma decimal: e.g. 15.979,00 or 1.299,50
        comma_match = re.search(r"([\d\.]+),(\d{1,2})", cleaned)
        if comma_match:
            int_part = comma_match.group(1).replace(".", "")
            dec_part = comma_match.group(2)
            return float(f"{int_part}.{dec_part}")

        # Plain integer format with dot thousand separator: e.g. 15.979
        dot_match = re.search(r"([\d\.]+)", cleaned)
        if dot_match:
            num = dot_match.group(1).replace(".", "")
            return float(num)

        raise ValueError(f"Could not parse valid price from: {price_str!r}")

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """
        Parses an Amazon Turkey single product page.
        Extracts title, effective price, basis/campaign price (if discounted), and stock status.
        """
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")

        # 1. Product Title
        title_el = soup.find(id="productTitle")
        if title_el:
            title = title_el.get_text(strip=True)
        elif soup.title:
            title = soup.title.get_text(strip=True).replace("Amazon.com.tr:", "").replace("Amazon.com.tr", "").strip()
        else:
            return None

        if not title:
            return None

        # 2. Stock Availability
        avail_el = soup.select_one("#availability span") or soup.select_one("#availability")
        avail_text = avail_el.get_text(strip=True).lower() if avail_el else ""
        out_of_stock_keywords = [
            "mevcut değil",
            "temin edilemiyor",
            "stokta yok",
            "currently unavailable",
            "temporarily out of stock",
        ]
        is_in_stock = not any(kw in avail_text for kw in out_of_stock_keywords)

        # Check outOfStock div or buybox availability
        if soup.select_one("#outOfStock") and not soup.select_one(".a-price .a-offscreen"):
            is_in_stock = False

        # 3. Price extraction
        # Current price (price to pay)
        price_el = (
            soup.select_one("#corePriceDisplay_desktop_feature_div span.a-price span.a-offscreen")
            or soup.select_one("#corePrice_desktop span.a-price span.a-offscreen")
            or soup.select_one("span.a-price.aok-align-center span.a-offscreen")
            or soup.select_one("span.apexPriceToPay span.a-offscreen")
            or soup.select_one("span.a-price span.a-offscreen")
        )

        current_price = None
        if price_el:
            try:
                current_price = self.clean_price(price_el.get_text())
            except ValueError:
                current_price = None

        if current_price is None:
            # If no price could be found and product is out of stock, default price to 0.0
            if not is_in_stock:
                current_price = 0.0
            else:
                return None

        # 4. Basis price / Campaign (if on deal / discount)
        basis_el = (
            soup.select_one("span.basisPrice span.a-offscreen")
            or soup.select_one("span.a-text-price span.a-offscreen")
        )
        basis_price = None
        if basis_el:
            try:
                basis_price = self.clean_price(basis_el.get_text())
            except ValueError:
                basis_price = None

        normal_price = current_price
        campaign_price = None
        campaign_name = None

        if basis_price is not None and basis_price > current_price > 0:
            normal_price = basis_price
            campaign_price = current_price
            campaign_name = "Amazon Fırsatı"

        clean_url = self.canonicalize_url(url)

        return ParsedProduct(
            url=clean_url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
        )

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """
        Parses an Amazon search result or category listing page.
        """
        if not html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        cards = soup.select('div[data-component-type="s-search-result"]')
        for card in cards:
            title_el = card.select_one("h2 span") or card.select_one("h2")
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue

            link_el = card.select_one("h2 a") or card.select_one("a.a-link-normal[href*='/dp/']")
            if not link_el or not link_el.get("href"):
                continue

            href = link_el["href"]
            if href.startswith("/"):
                raw_url = f"{self.BASE_URL}{href}"
            else:
                raw_url = href

            clean_url = self.canonicalize_url(raw_url)

            # Price
            price_el = card.select_one("span.a-price span.a-offscreen")
            if not price_el:
                continue

            try:
                price = self.clean_price(price_el.get_text())
            except ValueError:
                continue

            # Basis price
            basis_el = card.select_one("span.a-text-price span.a-offscreen")
            basis_price = None
            if basis_el:
                try:
                    basis_price = self.clean_price(basis_el.get_text())
                except ValueError:
                    basis_price = None

            normal_price = price
            campaign_price = None
            campaign_name = None

            if basis_price is not None and basis_price > price:
                normal_price = basis_price
                campaign_price = price
                campaign_name = "Amazon Fırsatı"

            # Stock check on listing card (e.g. Currently unavailable)
            card_text = card.get_text().lower()
            is_in_stock = not ("şu anda mevcut değil" in card_text or "currently unavailable" in card_text)

            products.append(
                ParsedProduct(
                    url=clean_url,
                    title=title,
                    normal_price=normal_price,
                    campaign_price=campaign_price,
                    campaign_name=campaign_name,
                    is_in_stock=is_in_stock,
                )
            )

        return products
