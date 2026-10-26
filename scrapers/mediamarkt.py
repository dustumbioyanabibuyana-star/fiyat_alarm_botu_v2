import threading
"""
MediaMarkt Scraper Module.
Parses category pages and single product pages from mediamarkt.com.tr.
Uses curl_cffi with Chrome TLS impersonation to bypass Akamai / Cloudflare bot protection.
Accurately captures base prices and 'sepette indirim' (mms-promoflag) basket discounts.
"""

import re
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


class MediaMarktScraper(BaseScraper):
    """Scraper implementation for MediaMarkt (mediamarkt.com.tr)."""

    BASE_URL = "https://www.mediamarkt.com.tr"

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
        """Fetches raw HTML from MediaMarkt using curl_cffi with automatic retry and requests fallback."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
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
          - '₺129.999,–' -> 129999.0
          - '₺129999,00' -> 129999.0
          - '79.999,-' -> 79999.0
          - '-3.999,95 ₺' -> 3999.95
          - '4.299 TL' -> 4299.0
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY", "–", "-"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        if not cleaned:
            raise ValueError(f"Empty price string: {price_str!r}")

        if not any(char.isdigit() for char in cleaned):
            raise ValueError(f"No numeric digits found in price: {price_str!r}")

        if "." in cleaned and "," in cleaned:
            if cleaned.rfind(".") < cleaned.rfind(","):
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
        Parses all product cards from a MediaMarkt category page.
        Extracts title, URL, standard price, and basket discounts (mms-promoflag).
        """
        if not html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        cards = soup.find_all(attrs={"data-test": "mms-product-card"})

        products: List[ParsedProduct] = []

        for card in cards:
            # 1. Title
            title_elem = card.find(attrs={"data-test": "product-title"})
            if not title_elem:
                title_elem = card.find("h3") or card.find("h2")
            title = title_elem.get_text(strip=True) if title_elem else ""

            # 2. URL
            link_elem = card.find("a", attrs={"data-test": "mms-router-link-product-list-item-link"})
            if not link_elem:
                link_elem = card.find("a", href=True)
            if not link_elem or not link_elem.get("href"):
                continue

            raw_url = link_elem["href"].strip()
            url = urljoin(self.BASE_URL, raw_url)

            # 3. Base Price
            normal_price = 0.0
            price_container = card.find(attrs={"data-test": "cofr-price product-price"})
            if not price_container:
                price_container = card.find(attrs={"data-test": re.compile(r"price", re.I)})

            if price_container:
                spans = price_container.find_all("span")
                for sp in spans:
                    text = sp.get_text(strip=True)
                    if any(c.isdigit() for c in text):
                        try:
                            val = self.clean_price(text)
                            if val > 0:
                                normal_price = val
                                break
                        except ValueError:
                            continue

            if normal_price == 0.0:
                continue

            # 4. Basket discount (mms-promoflag, e.g. -3.999,95 ₺ sepette indirim)
            campaign_price: Optional[float] = None
            campaign_name: Optional[str] = None

            flag = card.find(attrs={"data-test": "mms-promoflag"})
            if flag:
                flag_text = flag.get_text(strip=True)
                if "sepette indirim" in flag_text.lower():
                    match = re.search(r"[-]?\s*([0-9\.,]+)\s*₺", flag_text)
                    if match:
                        try:
                            discount_amount = self.clean_price(match.group(1))
                            if 0 < discount_amount < normal_price:
                                campaign_price = round(normal_price - discount_amount, 2)
                                campaign_name = f"Sepette {match.group(1)} TL İndirim"
                        except ValueError:
                            pass

            # 5. Stock status
            is_in_stock = True
            card_text = card.get_text().upper()
            if "TÜKENDİ" in card_text or "STOKTA YOK" in card_text:
                is_in_stock = False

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
        """Parses a single product detail page on MediaMarkt."""
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")
        title_elem = soup.find(attrs={"data-test": "product-title"}) or soup.find("h1")
        if not title_elem:
            return None

        title = title_elem.get_text(strip=True)
        if not title or "404" in title:
            return None

        normal_price = 0.0
        price_elem = soup.find(attrs={"data-test": "cofr-price product-price"}) or soup.find(attrs={"data-test": "mms-price"})
        if price_elem:
            for sp in price_elem.find_all("span"):
                text = sp.get_text(strip=True)
                if any(c.isdigit() for c in text):
                    try:
                        val = self.clean_price(text)
                        if val > 0:
                            normal_price = val
                            break
                    except ValueError:
                        continue

        if normal_price == 0.0:
            return None

        campaign_price = None
        campaign_name = None
        flag = soup.find(attrs={"data-test": "mms-promoflag"})
        if flag:
            flag_text = flag.get_text(strip=True)
            if "sepette indirim" in flag_text.lower():
                match = re.search(r"[-]?\s*([0-9\.,]+)\s*₺", flag_text)
                if match:
                    try:
                        discount_amount = self.clean_price(match.group(1))
                        if 0 < discount_amount < normal_price:
                            campaign_price = round(normal_price - discount_amount, 2)
                            campaign_name = f"Sepette {match.group(1)} TL İndirim"
                    except ValueError:
                        pass

        is_in_stock = True
        btn_add = soup.find(attrs={"data-test": "cofr-add-to-basket-button"}) or soup.find(attrs={"data-sctrack": "add-to-basket-btn"})
        if not btn_add or "disabled" in btn_add.get("class", []):
            is_in_stock = False

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
        )
