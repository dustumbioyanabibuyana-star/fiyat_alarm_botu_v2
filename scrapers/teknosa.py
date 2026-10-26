import threading
"""
Teknosa Scraper Module.
Parses category pages and single product pages from teknosa.com.
Uses curl_cffi with Chrome TLS impersonation to bypass Cloudflare protection.
Captures standard prices and TeknosaClub loyalty discounts.
"""

import time
from typing import List, Optional
from urllib.parse import urljoin
from bs4 import BeautifulSoup, Tag
from curl_cffi import requests as cffi_requests

try:
    from .base import BaseScraper, ParsedProduct
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct


class TeknosaScraper(BaseScraper):
    """Scraper implementation for Teknosa (teknosa.com) with Cloudflare bypass."""

    BASE_URL = "https://www.teknosa.com"

    def __init__(self, session=None) -> None:
        super().__init__()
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
        """Fetches raw HTML from Teknosa using curl_cffi to bypass Cloudflare Turnstile with automatic retry and requests fallback."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "DNT": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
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
                # Fallback to standard requests (uses Windows OS native DNS resolver)
                try:
                    resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15, verify=False)
                    resp.raise_for_status()
                    return resp.text
                except Exception as inner_e:
                    last_err = inner_e

                # Reset curl session for next attempt
                try:
                    self.cffi_session = cffi_requests.Session(impersonate="chrome124")
                except Exception:
                    pass

                if attempt < 3:
                    time.sleep(1.5)
        raise last_err

    def clean_price(self, price_str: str) -> float:
        """
        Cleans and parses a Turkish retail price string into float.
        Handles variations such as:
          - '13.999,00 TL' -> 13999.0
          - '13.499 TL' -> 13499.0
          - '13499.0' -> 13499.0
          - '491799.0' -> 491799.0
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        if not cleaned:
            raise ValueError(f"Empty price string: {price_str!r}")

        if not any(char.isdigit() for char in cleaned):
            raise ValueError(f"No numeric digits found in price: {price_str!r}")

        if "." in cleaned and "," in cleaned:
            if cleaned.rfind(".") < cleaned.rfind(","):
                # Standard Turkish format: 13.999,00 -> 13999.00
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".")
        elif "." in cleaned:
            parts = cleaned.split(".")
            if len(parts) > 2:
                cleaned = "".join(parts)
            elif len(parts) == 2:
                if len(parts[1]) == 3:
                    cleaned = "".join(parts)
                else:
                    cleaned = f"{parts[0]}.{parts[1]}"

        try:
            return float(cleaned)
        except ValueError as err:
            raise ValueError(f"Could not convert {price_str!r} to float: {err}") from err

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """
        Parses all product cards from a Teknosa category or search listing HTML.
        Extracts product title, relative URL, general price, and TeknosaClub loyalty price.
        """
        if not html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        product_elements = soup.select("#product-item, div.prd-inner, div[data-product-id]")

        # Deduplicate
        seen_ids = set()
        cards: List[Tag] = []
        for el in product_elements:
            pid = el.get("data-product-id") or el.get("id")
            if pid and pid in seen_ids:
                continue
            if pid:
                seen_ids.add(pid)
            cards.append(el)

        products: List[ParsedProduct] = []

        for card in cards:
            # 1. Product Title
            title = card.get("data-product-name", "").strip()
            if not title:
                title_elem = card.select_one(".prd-title, h3")
                if title_elem:
                    title = title_elem.get_text(strip=True)

            # 2. Product URL
            raw_url = card.get("data-product-url", "").strip()
            if not raw_url:
                link_elem = card.select_one("a.prd-link, a[href]")
                if link_elem:
                    raw_url = link_elem.get("href", "").strip()

            if not raw_url:
                continue
            url = urljoin(self.BASE_URL, raw_url)

            # 3. Stock Status
            stock_attr = (card.get("data-product-stock") or "Y").upper()
            is_in_stock = stock_attr == "Y"
            status_text = card.get("data-product-stock-status", "").upper()
            if any(term in status_text for term in ["TÜKENDİ", "TUKENDI", "STOKTA YOK"]):
                is_in_stock = False

            # 4. Prices (General vs TeknosaClub Loyalty)
            normal_price = 0.0
            campaign_price: Optional[float] = None
            campaign_name: Optional[str] = None

            # Check for explicit hidden input fields in Teknosa DOM
            gen_input = card.select_one("#generalPi, input[name='generalPi']")
            loyalty_input = card.select_one("#loyaltyPi, input[name='loyaltyPi']")

            if gen_input and gen_input.get("value"):
                try:
                    normal_price = self.clean_price(gen_input["value"])
                except ValueError:
                    normal_price = 0.0

            if normal_price == 0.0:
                raw_price = card.get("data-product-price") or card.get("data-price-without-discount")
                if raw_price:
                    try:
                        normal_price = self.clean_price(str(raw_price))
                    except ValueError:
                        normal_price = 0.0

            if normal_price == 0.0:
                price_span = card.select_one(".prc.prc-first, .prc")
                if price_span:
                    try:
                        normal_price = self.clean_price(price_span.get_text())
                    except ValueError:
                        normal_price = 0.0

            # Loyalty (TeknosaClub) Price Check
            if loyalty_input and loyalty_input.get("value"):
                try:
                    loyalty_price = self.clean_price(loyalty_input["value"])
                    if 0.0 < loyalty_price < normal_price:
                        campaign_price = loyalty_price
                        campaign_name = "TeknosaClub Üyelere Özel"
                except ValueError:
                    pass

            # If loyalty input was not found, check .prd-cart-plp-price discount container
            if campaign_price is None:
                loyalty_elem = card.select_one(".pdp-cart-discount-m, .pdp-cart-discount, .prd-cart-plp-price")
                if loyalty_elem:
                    sepet_span = card.select_one(".prc.prc-third, .prd-cart-plp .prc")
                    if sepet_span:
                        try:
                            l_price = self.clean_price(sepet_span.get_text())
                            if 0.0 < l_price < normal_price:
                                campaign_price = l_price
                                campaign_name = "TeknosaClub Üyelere Özel"
                        except ValueError:
                            pass

            if not title and normal_price == 0.0:
                continue

            products.append(
                ParsedProduct(
                    url=url,
                    title=title,
                    normal_price=normal_price,
                    campaign_price=campaign_price,
                    campaign_name=campaign_name,
                    is_in_stock=is_in_stock,
                )
            )

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single product detail page on Teknosa."""
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")
        title_elem = soup.select_one("h1.pdp-title, h1, .product-title")
        if not title_elem:
            return None

        title = title_elem.get_text(strip=True)
        if not title or "404" in title:
            return None

        # Prices
        normal_price = 0.0
        campaign_price = None
        campaign_name = None

        gen_input = soup.select_one("#generalPi, input[name='generalPi']")
        loyalty_input = soup.select_one("#loyaltyPi, input[name='loyaltyPi']")

        if gen_input and gen_input.get("value"):
            try:
                normal_price = self.clean_price(gen_input["value"])
            except ValueError:
                normal_price = 0.0

        if normal_price == 0.0:
            price_elem = soup.select_one(".pdp-price, .prc, span[data-product-price]")
            if price_elem:
                try:
                    normal_price = self.clean_price(price_elem.get_text())
                except ValueError:
                    normal_price = 0.0

        if loyalty_input and loyalty_input.get("value"):
            try:
                loyalty_price = self.clean_price(loyalty_input["value"])
                if 0.0 < loyalty_price < normal_price:
                    campaign_price = loyalty_price
                    campaign_name = "TeknosaClub Üyelere Özel"
            except ValueError:
                pass

        # Stock status
        is_in_stock = True
        btn_add = soup.select_one("#addToCartButton, .btn-add-to-cart")
        if not btn_add:
            full_text = soup.get_text().upper()
            if "TÜKENDİ" in full_text or "STOKTA YOK" in full_text:
                is_in_stock = False

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
        )
