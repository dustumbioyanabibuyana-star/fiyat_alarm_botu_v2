"""
Tebilon Scraper Module for Fiyat Alarm Botu.
Handles category and single product parsing from tebilon.com (T-Soft infrastructure).
Supports Cloudflare / TLS fingerprint impersonation via curl_cffi.
"""

import html as html_lib
import logging
import re
import threading
import time
from typing import List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag
import requests

try:
    from curl_cffi import requests as cffi_requests
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False

try:
    from .base import BaseScraper, ParsedProduct
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct

logger = logging.getLogger("fiyat_alarm_botu.scrapers.tebilon")


class TebilonScraper(BaseScraper):
    """Scraper implementation for Tebilon (tebilon.com)."""

    BASE_URL = "https://www.tebilon.com"

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        super().__init__(session=session)
        self._local = threading.local()

    @property
    def cffi_session(self):
        if not HAS_CURL_CFFI:
            return None
        if not hasattr(self._local, "session") or self._local.session is None:
            self._local.session = cffi_requests.Session(impersonate="chrome124")
        return self._local.session

    @cffi_session.setter
    def cffi_session(self, val):
        if not hasattr(self, "_local"):
            self._local = threading.local()
        self._local.session = val

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML from Tebilon with TLS impersonation or requests fallback."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            **(headers or {}),
        }

        if hasattr(requests.Session.get, "mock"):
            resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15)
            resp.raise_for_status()
            return resp.text

        if HAS_CURL_CFFI and self.cffi_session:
            profiles = ["chrome124", "chrome120", "safari17_0"]
            last_err = None
            for attempt in range(1, 4):
                try:
                    resp = self.cffi_session.get(url, headers=req_headers, timeout=25, verify=False)
                    if resp.status_code == 403 or "challenge-running" in resp.text:
                        next_profile = profiles[attempt % len(profiles)]
                        self.cffi_session = cffi_requests.Session(impersonate=next_profile)
                        if attempt < 3:
                            time.sleep(1.5 * attempt)
                            continue
                        raise ConnectionError("Tebilon Cloudflare koruması devrede (403).")
                    resp.raise_for_status()
                    return resp.text
                except ConnectionError:
                    raise
                except Exception as e:
                    last_err = e
                    next_profile = profiles[attempt % len(profiles)]
                    self.cffi_session = cffi_requests.Session(impersonate=next_profile)
                    if attempt < 3:
                        time.sleep(1.5 * attempt)
            if last_err:
                raise last_err

        resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **req_headers}, timeout=15)
        resp.raise_for_status()
        return resp.text

    def clean_price(self, price_str: str) -> float:
        """
        Parses a Turkish retail price string into float.
        Examples: '24.999,00 TL' -> 24999.0, '15.000 TL' -> 15000.0, '850,25 TL' -> 850.25
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = (
            price_str.replace("\xa0", " ")
            .replace("&nbsp;", " ")
            .replace("TL", "")
            .replace("₺", "")
            .strip()
        )

        match = re.search(r"[\d\.\,]+", cleaned)
        if not match:
            raise ValueError(f"Could not extract numeric price from: {price_str!r}")

        num_str = match.group(0).strip()
        if "," in num_str and "." in num_str:
            num_str = num_str.replace(".", "").replace(",", ".")
        elif "," in num_str:
            num_str = num_str.replace(",", ".")
        elif "." in num_str:
            parts = num_str.split(".")
            if len(parts[-1]) == 3 or len(parts) > 2:
                num_str = num_str.replace(".", "")

        try:
            val = float(num_str)
            if val <= 0:
                raise ValueError(f"Cleaned price <= 0: {val}")
            return val
        except ValueError as e:
            raise ValueError(f"Could not convert {num_str!r} to float: {e}") from e

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses a Tebilon category/listing page."""
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        cards = soup.select(".productItem, .product-item, div[data-product-id]")
        for card in cards:
            try:
                # Title & URL
                title_elem = card.select_one(".product-title a, .productName a, a.product-detail-link, a.product-title, h3 a, h2 a")
                if not title_elem:
                    continue

                title = title_elem.get_text(strip=True)
                raw_url = title_elem.get("href", "")
                if not raw_url:
                    link_elem = card.select_one("a[href]")
                    if link_elem:
                        raw_url = link_elem.get("href", "")
                if not raw_url:
                    continue
                product_url = urljoin(self.BASE_URL, raw_url)

                # Stock check
                card_classes = " ".join(card.get("class", []))
                card_text = card.get_text().lower()
                stock_attr = card.get("data-stock")
                is_in_stock = True
                if (
                    "out-of-stock" in card_classes
                    or stock_attr == "0"
                    or "tükendi" in card_text
                    or "stokta yok" in card_text
                ):
                    if card.select_one(".out-of-stock, .stock-badge, .t-out-of-stock") or stock_attr == "0":
                        is_in_stock = False

                # Prices
                old_elem = card.select_one(".oldPrice, .product-old-price, del")
                curr_elem = card.select_one(".currentPrice, .discountPrice, .product-price, ins")

                normal_price = 0.0
                campaign_price = None

                if old_elem and curr_elem:
                    try:
                        normal_price = self.clean_price(old_elem.get_text())
                        campaign_price = self.clean_price(curr_elem.get_text())
                    except Exception:
                        pass
                elif curr_elem:
                    try:
                        normal_price = self.clean_price(curr_elem.get_text())
                    except Exception:
                        pass

                if normal_price <= 0:
                    continue

                # Campaign badge/text if any
                camp_elem = card.select_one(".basket-discount, .campaign-text, .cart-discount")
                camp_name = camp_elem.get_text(strip=True) if camp_elem else None

                products.append(
                    ParsedProduct(
                        url=product_url,
                        title=title,
                        normal_price=normal_price,
                        campaign_price=campaign_price,
                        campaign_name=camp_name,
                        is_in_stock=is_in_stock,
                    )
                )
            except Exception as e:
                logger.debug(f"Tebilon kart hatası: {e}")
                continue

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single Tebilon product detail page."""
        soup = BeautifulSoup(html, "html.parser")

        title_elem = soup.select_one("h1.product-title, h1#product-name, h1.productName, h1")
        if not title_elem:
            return None
        title = title_elem.get_text(strip=True)

        # Stock check
        is_in_stock = True
        stock_elem = soup.select_one(".out-of-stock, .t-out-of-stock")
        cart_btn = soup.select_one(".btn-add-to-cart, #btn-add-to-cart")
        if stock_elem or (cart_btn and ("disabled" in cart_btn.get("class", []) or "tükendi" in cart_btn.get_text().lower() or "stokta yok" in cart_btn.get_text().lower())):
            is_in_stock = False

        # Prices
        old_elem = soup.select_one(".product-price-old, .oldPrice, del")
        curr_elem = soup.select_one(".product-price-current, .currentPrice, .price-container .price, ins")

        normal_price = 0.0
        campaign_price = None

        if old_elem and curr_elem:
            try:
                normal_price = self.clean_price(old_elem.get_text())
                campaign_price = self.clean_price(curr_elem.get_text())
            except Exception:
                pass
        elif curr_elem:
            try:
                normal_price = self.clean_price(curr_elem.get_text())
            except Exception:
                pass

        if normal_price <= 0:
            return None

        camp_elem = soup.select_one(".basket-discount, .campaign-text")
        camp_name = camp_elem.get_text(strip=True) if camp_elem else None

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=camp_name,
            is_in_stock=is_in_stock,
        )
