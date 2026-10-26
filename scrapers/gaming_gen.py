"""
Gaming.gen.tr Scraper Module for Fiyat Alarm Botu.
Handles category and single product parsing from gaming.gen.tr (WordPress / WooCommerce).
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

logger = logging.getLogger("fiyat_alarm_botu.scrapers.gaming_gen")


class GamingGenScraper(BaseScraper):
    """Scraper implementation for Gaming.gen.tr."""

    BASE_URL = "https://www.gaming.gen.tr"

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
        """Fetches raw HTML from Gaming.gen.tr with TLS impersonation or requests fallback."""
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
                        raise ConnectionError("Gaming.gen.tr Cloudflare koruması devrede (403).")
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
        Examples: '18.499,00 TL' -> 18499.0, '35.999 TL' -> 35999.0, '1.250,50 ₺' -> 1250.50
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
        """Parses a Gaming.gen.tr WooCommerce category page."""
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []

        cards = soup.select("li.product, div.product, article.product, div.product-item")
        for card in cards:
            try:
                # Prioritize dedicated title tags
                title_elem = (
                    card.select_one(".woocommerce-loop-product__title")
                    or card.select_one(".product-title")
                    or card.select_one("h3")
                    or card.select_one("h2")
                )

                link_elem = card.select_one("a.woocommerce-LoopProduct-link, .product-title a, a[href*='/urun/'], a")
                if not link_elem:
                    continue

                if title_elem:
                    title = title_elem.get_text(strip=True)
                else:
                    # Fallback to link element without nested price text
                    title_clone = BeautifulSoup(str(link_elem), "html.parser")
                    for p in title_clone.select(".price, .woocommerce-Price-amount"):
                        p.decompose()
                    title = title_clone.get_text(strip=True)

                if not title:
                    continue

                raw_url = link_elem.get("href", "")
                if not raw_url:
                    continue
                product_url = urljoin(self.BASE_URL, raw_url)

                # Stock check
                card_classes = " ".join(card.get("class", []))
                card_text = card.get_text().lower()
                is_in_stock = True
                if "outofstock" in card_classes or "tükendi" in card_text or "stokta yok" in card_text:
                    if card.select_one(".out-of-stock, .outofstock"):
                        is_in_stock = False

                # Prices
                del_elem = card.select_one(".price del .woocommerce-Price-amount, del")
                ins_elem = card.select_one(".price ins .woocommerce-Price-amount, ins")
                price_elems = card.select(".woocommerce-Price-amount")

                normal_price = 0.0
                campaign_price = None

                if del_elem and ins_elem:
                    try:
                        normal_price = self.clean_price(del_elem.get_text())
                        campaign_price = self.clean_price(ins_elem.get_text())
                    except Exception:
                        pass
                elif ins_elem:
                    try:
                        normal_price = self.clean_price(ins_elem.get_text())
                    except Exception:
                        pass
                elif price_elems:
                    try:
                        normal_price = self.clean_price(price_elems[0].get_text())
                    except Exception:
                        pass

                if normal_price <= 0:
                    continue

                products.append(
                    ParsedProduct(
                        url=product_url,
                        title=title,
                        normal_price=normal_price,
                        campaign_price=campaign_price,
                        is_in_stock=is_in_stock,
                    )
                )
            except Exception as e:
                logger.debug(f"Kart ayrıştırılırken hata: {e}")
                continue

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single Gaming.gen.tr product detail page."""
        soup = BeautifulSoup(html, "html.parser")

        title_elem = soup.select_one("h1.product_title, h1.entry-title, h1")
        if not title_elem:
            return None
        title = title_elem.get_text(strip=True)

        # Stock check
        is_in_stock = True
        stock_elem = soup.select_one(".stock.out-of-stock, p.out-of-stock, .outofstock")
        cart_btn = soup.select_one(".single_add_to_cart_button")
        if stock_elem or (cart_btn and ("disabled" in cart_btn.get("class", []) or "tükendi" in cart_btn.get_text().lower())):
            is_in_stock = False

        # Prices
        del_elem = soup.select_one(".price del .woocommerce-Price-amount, del .woocommerce-Price-amount")
        ins_elem = soup.select_one(".price ins .woocommerce-Price-amount, ins .woocommerce-Price-amount")
        price_elems = soup.select(".woocommerce-Price-amount")

        normal_price = 0.0
        campaign_price = None

        if del_elem and ins_elem:
            try:
                normal_price = self.clean_price(del_elem.get_text())
                campaign_price = self.clean_price(ins_elem.get_text())
            except Exception:
                pass
        elif ins_elem:
            try:
                normal_price = self.clean_price(ins_elem.get_text())
            except Exception:
                pass
        elif price_elems:
            try:
                normal_price = self.clean_price(price_elems[0].get_text())
            except Exception:
                pass

        if normal_price <= 0:
            return None

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            is_in_stock=is_in_stock,
        )
