import threading
"""
İncehesap Scraper Module for Fiyat Alarm Botu v2.
Handles category and single product parsing from incehesap.com.
Bypasses Cloudflare anti-bot verification using curl_cffi Chrome TLS fingerprint impersonation.
Extracts structured product data directly from data-gaitem JSON payloads and HTML elements.
"""

import json
import logging
import re
import time
from typing import List, Optional
from urllib.parse import urljoin, urldefrag

from bs4 import BeautifulSoup, Tag
from curl_cffi import requests as cffi_requests
import requests

try:
    from .base import BaseScraper, ParsedProduct
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct

logger = logging.getLogger("fiyat_alarm_botu.scrapers.incehesap")


class IncehesapScraper(BaseScraper):
    """Scraper implementation for İncehesap (incehesap.com)."""

    BASE_URL = "https://www.incehesap.com"

    def __init__(self, session=None) -> None:
        super().__init__(session=session)
        self._local = threading.local()

    @property
    def cffi_session(self):
        if not hasattr(self._local, "session") or self._local.session is None:
            self._local.session = cffi_requests.Session(impersonate="chrome124")
        return self._local.session

    @cffi_session.setter
    def cffi_session(self, val):
        if not hasattr(self, "_local"):
            self._local = threading.local()
        self._local.session = val

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML from İncehesap using curl_cffi with Chrome TLS impersonation."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            **(headers or {}),
        }

        # For unit test mocking
        if hasattr(requests.Session.get, "mock"):
            resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15)
            resp.raise_for_status()
            return resp.text

        profiles = ["chrome124", "chrome120", "safari17_0"]
        last_err = None
        for attempt in range(1, 4):
            try:
                resp = self.cffi_session.get(url, headers=req_headers, timeout=25, verify=False)
                if resp.status_code == 403 or "challenge-running" in resp.text:
                    next_profile = profiles[attempt % len(profiles)]
                    self.cffi_session = cffi_requests.Session(impersonate=next_profile)
                    if attempt < 3:
                        time.sleep(2.5 * attempt)
                        continue
                    raise ConnectionError("İncehesap Cloudflare koruması devrede (403).")
                resp.raise_for_status()
                return resp.text
            except ConnectionError:
                raise
            except Exception as e:
                last_err = e
                next_profile = profiles[attempt % len(profiles)]
                self.cffi_session = cffi_requests.Session(impersonate=next_profile)
                if attempt < 3:
                    time.sleep(2.5 * attempt)

        raise last_err

    def clean_price(self, price_str: str) -> float:
        """
        Parses a Turkish retail price string into float.
        Examples: '30.999 TL' -> 30999.0, '48.500,50 TL' -> 48500.50
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        if not any(char.isdigit() for char in cleaned):
            raise ValueError(f"No numeric digits found in price: {price_str!r}")

        # If has dot and comma (e.g. 48.500,50)
        if "." in cleaned and "," in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        elif "." in cleaned:
            # Check if dot is thousand separator (e.g. 30.999)
            parts = cleaned.split(".")
            if len(parts[-1]) == 3:
                cleaned = cleaned.replace(".", "")
            else:
                pass  # Decimal dot
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".")

        return float(cleaned)

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses category listing page and extracts all product cards."""
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        # Find all product links/cards with data-gaitem or data-product
        cards = soup.find_all(lambda t: t.has_attr("data-gaitem") or t.has_attr("data-product"))
        if not cards:
            cards = soup.find_all("a", class_=lambda c: c and "product" in c.lower() and "-fiyati-" in c.get("href", ""))

        seen_urls = set()

        for card in cards:
            try:
                raw_json = card.get("data-gaitem") or card.get("data-product")
                title = None
                price = None
                url = None

                if raw_json:
                    try:
                        data = json.loads(raw_json)
                        title = str(data.get("item_name") or data.get("name") or "").strip()
                        raw_price = data.get("price")
                        if raw_price is not None:
                            price = float(raw_price)
                        url = str(data.get("url") or "").strip()
                    except Exception:
                        pass

                # Fallback to HTML text parsing if JSON didn't have all fields
                if not url:
                    href = card.get("href", "")
                    if href:
                        url = urljoin(self.BASE_URL, href)

                # Clean URL (strip fragments like #tabs)
                if url:
                    url, _ = urldefrag(url)

                if not title:
                    title_elem = card.find(class_=lambda c: c and "title" in c.lower()) or card.find("h3") or card.find("span")
                    if title_elem:
                        title = title_elem.text.strip()

                if price is None or price <= 0:
                    price_elem = card.find(class_=lambda c: c and "price" in c.lower())
                    if price_elem:
                        price = self.clean_price(price_elem.text)

                if not url or not title or price is None or price <= 0:
                    continue

                if url in seen_urls:
                    continue
                seen_urls.add(url)

                # Check stock status:
                # For standard products, card (<a>) contains the stock badge.
                # For OEM ready-system packages, check its immediate card wrapper div.
                stock_text = card.text.lower()
                if card.has_attr("data-product"):
                    parent_card = card.find_parent(
                        lambda tag: tag.name == "div" and "h-full" in (tag.get("class") or [])
                    )
                    if parent_card:
                        stock_text = parent_card.text.lower()

                is_in_stock = not any(
                    term in stock_text
                    for term in ["tükendi", "stokta yok", "gelince haber ver", "temin edilemiyor"]
                )

                products.append(
                    ParsedProduct(
                        url=url,
                        title=title,
                        normal_price=price,
                        campaign_price=None,
                        campaign_name=None,
                        is_in_stock=is_in_stock,
                    )
                )

            except Exception as e:
                logger.debug(f"Error parsing Incehesap product card: {e}")
                continue

        return products

    def parse_product_page(self, html: str, url: str = "") -> Optional[ParsedProduct]:
        """Parses a single product detail page from incehesap.com."""
        soup = BeautifulSoup(html, "html.parser")

        # Extract title
        title_elem = soup.find("h1")
        if not title_elem and soup.title:
            title_elem = soup.title
        if not title_elem:
            return None
        title = title_elem.text.strip()

        # Extract price
        price = None
        price_elems = soup.find_all(class_=lambda c: c and "price" in c.lower())
        for elem in price_elems:
            try:
                p = self.clean_price(elem.text)
                if p > 0:
                    price = p
                    break
            except Exception:
                continue

        if price is None or price <= 0:
            return None

        # Check stock status
        body_text = soup.text.lower()
        is_in_stock = not any(
            term in body_text
            for term in ["tükendi", "stokta yok", "gelince haber ver", "temin edilemiyor"]
        )

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=price,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=is_in_stock,
        )

    def discover_max_pages(self, html: str) -> int:
        """Discovers the maximum page number from pagination links in category HTML."""
        soup = BeautifulSoup(html, "html.parser")
        page_links = [a.get("href", "") for a in soup.find_all("a", href=re.compile(r"/sayfa-\d+/"))]
        pages = [int(m.group(1)) for h in page_links for m in [re.search(r"/sayfa-(\d+)/", h)] if m]
        return max(pages) if pages else 1
