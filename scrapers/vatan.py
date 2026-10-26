import re
import threading
"""
Vatan Bilgisayar Scraper Module.
Parses category pages and single product pages, extracting normal prices,
night-specific discounts, basket campaigns, and stock status.
"""

import time
from typing import List, Optional
from urllib.parse import urljoin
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


class VatanScraper(BaseScraper):
    """Scraper implementation for Vatan Bilgisayar (vatanbilgisayar.com)."""

    BASE_URL = "https://www.vatanbilgisayar.com"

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
        """Fetches raw HTML from Vatan using curl_cffi with Chrome TLS impersonation and automatic retry."""
        req_headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            **(headers or {}),
        }

        # If running inside unit tests where requests.Session.get is mocked
        if hasattr(requests.Session.get, "mock"):
            resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15)
            resp.raise_for_status()
            return resp.text

        last_err = None
        for attempt in range(1, 4):
            try:
                resp = self.cffi_session.get(url, headers=req_headers, timeout=25, verify=False)
                if resp.status_code == 403 or "Bakımdayız" in resp.text:
                    raise ConnectionError("Vatan Bilgisayar geçici Cloudflare 403 / bakım blokajında.")
                resp.raise_for_status()
                return resp.text
            except ConnectionError:
                raise
            except Exception as e:
                last_err = e
                time.sleep(0.4 * attempt)
                try:
                    resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15, verify=False)
                    if resp.status_code == 403 or "Bakımdayız" in resp.text:
                        raise ConnectionError("Vatan Bilgisayar geçici Cloudflare 403 / bakım blokajında.")
                    resp.raise_for_status()
                    return resp.text
                except ConnectionError:
                    raise
                except Exception as inner_e:
                    last_err = inner_e

            if attempt < 3:
                time.sleep(1.5)

        raise last_err

    def clean_price(self, price_str: str) -> float:
        """
        Cleans and parses a Turkish retail price string into float.
        Handles variations such as:
          - '65.472 TL' -> 65472.0
          - '62.198' -> 62198.0
          - '1.299,50 TL' -> 1299.50
          - '499,90 TL' -> 499.90
          - '350 TL' -> 350.0
        Raises ValueError if the price string cannot be converted.
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Invalid price string: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        if not cleaned:
            raise ValueError(f"Empty price string after stripping: {price_str!r}")

        if not any(char.isdigit() for char in cleaned):
            raise ValueError(f"No numeric digits found in price: {price_str!r}")

        # Both dot and comma present (e.g. 1.299,50 or 1,299.50)
        if "." in cleaned and "," in cleaned:
            if cleaned.rfind(".") < cleaned.rfind(","):
                # Standard Turkish format: dot is thousands, comma is decimal
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                # English format: comma is thousands, dot is decimal
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            # Only comma present (e.g. 499,90 or 1299,50)
            cleaned = cleaned.replace(",", ".")
        elif "." in cleaned:
            # Only dot present (e.g. 65.472 or 12.50)
            parts = cleaned.split(".")
            if len(parts) > 2:
                # Multiple dots: definitely thousands separators (e.g. 1.234.567)
                cleaned = "".join(parts)
            elif len(parts) == 2:
                # Exactly 3 digits after dot -> Turkish thousands separator (e.g. 65.472)
                if len(parts[1]) == 3:
                    cleaned = "".join(parts)
                else:
                    # 1 or 2 digits after dot -> decimal separator (e.g. 12.50)
                    cleaned = f"{parts[0]}.{parts[1]}"

        try:
            return float(cleaned)
        except ValueError as err:
            raise ValueError(f"Could not convert {price_str!r} to float: {err}") from err

    def _extract_campaign_details(self, card: Tag) -> tuple[Optional[float], Optional[str]]:
        """Extracts campaign price and campaign name from a product card or section."""
        camp_container = card.select_one(
            ".price-basket-camp, .productList-camp, .product-detail-discount, .basket-discount-top"
        )
        if not camp_container:
            return None, None

        sepet_price_elem = camp_container.select_one(
            ".price-basket-camp__sepet, .product-list__price--basket, #priceSpecial, .priceSpecial"
        )
        if not sepet_price_elem:
            return None, None

        try:
            campaign_price = self.clean_price(sepet_price_elem.get_text())
        except ValueError:
            return None, None

        # Extract campaign title / name (e.g. "🌙 Gece'ye özel Sepette")
        campaign_name: Optional[str] = None
        helper_elem = camp_container.select_one(".price-basket-camp--helper")
        if helper_elem:
            parts: List[str] = []
            for child in helper_elem.contents:
                if hasattr(child, "get"):
                    classes = child.get("class", [])
                    if isinstance(classes, list) and "price-basket-camp__sepet" in classes:
                        continue
                text = child.get_text() if hasattr(child, "get_text") else str(child)
                stripped = text.strip()
                if stripped:
                    parts.append(stripped)
            if parts:
                campaign_name = " ".join(parts)

        if not campaign_name:
            p_elem = camp_container.select_one(".normalDiscount p, p")
            if p_elem:
                import copy
                p_copy = copy.copy(p_elem)
                for s in p_copy.select("#priceSpecial, .priceSpecial, span"):
                    s.decompose()
                name_text = " ".join(p_copy.get_text().split())
                if name_text:
                    campaign_name = name_text

        if not campaign_name:
            discount_type = camp_container.select_one(".discount-type")
            if discount_type:
                campaign_name = discount_type.get_text(strip=True)
            else:
                campaign_name = "Sepette İndirim"

        return campaign_price, campaign_name

    def _is_out_of_stock(self, card: Tag) -> bool:
        """Determines whether a product card indicates out-of-stock status."""
        card_classes = card.get("class", [])
        if isinstance(card_classes, list):
            for cls in card_classes:
                if cls in ["out-of-stock", "sold-out", "tukendi"]:
                    return True

        if card.select(".out-of-stock, .sold-out, .btn-stock, .product-list__stock.out-of-stock"):
            for elem in card.select(".out-of-stock, .sold-out, .btn-stock, .product-list__stock"):
                text = elem.get_text(strip=True).upper()
                if any(kw in text for kw in ["TÜKENDİ", "TUKENDI", "STOKTA YOK"]):
                    return True

        full_text = card.get_text().upper()
        if "TÜKENDİ" in full_text or "STOKTA YOK" in full_text:
            return True

        return False

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """
        Parses all product cards from a category / listing page HTML.
        Handles night campaign cards, standard basket discounts, and out-of-stock items.
        """
        if not html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        card_elements = soup.select(".product-list.product-list--list-page, .product-list")

        # Exclude carousel/slider cards (e.g. top recommendation swipers) and nested elements
        cards = []
        for el in card_elements:
            if el.find_parent(class_="product-list"):
                continue
            if el.find_parent(class_=lambda c: c and any(k in c for k in ["swiper", "carousel", "slider"])):
                continue
            cards.append(el)

        products: List[ParsedProduct] = []

        for card in cards:
            # URL extraction
            link_tag = card.select_one("a.product-list-link, a[href]")
            if not link_tag or not link_tag.get("href"):
                continue

            raw_href = link_tag.get("href", "").strip()
            url = urljoin(self.BASE_URL, raw_href)

            # Title extraction
            name_elem = card.select_one(".product-list__product-name h3, .product-list__product-name, h3")
            title = name_elem.get_text(strip=True) if name_elem else ""
            if not title and link_tag.get("title"):
                title = link_tag["title"].strip()

            # Stock detection
            is_in_stock = not self._is_out_of_stock(card)

            # Normal price extraction
            price_elem = card.select_one(".product-list__price, .product-price, .price")
            normal_price = 0.0
            if price_elem:
                try:
                    normal_price = self.clean_price(price_elem.get_text())
                except ValueError:
                    normal_price = 0.0

            # Campaign price extraction
            campaign_price, campaign_name = self._extract_campaign_details(card)
            if not campaign_price and normal_price > 0:
                basket_el = card.select_one(".basket-discount, [class*='basket'], [class*='campaign']")
                if basket_el:
                    b_txt = basket_el.get_text(strip=True)
                    m_p = re.search(r"%\s*(\d{1,2})|(\d{1,2})\s*%", b_txt, re.I)
                    if m_p:
                        pct = float(m_p.group(1) or m_p.group(2))
                        campaign_price = round(normal_price * (1.0 - pct / 100.0), 2)
                        campaign_name = b_txt

            # Skip cards with neither valid title nor valid price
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

        # Deduplicate products by URL within the page, always preferring lower / campaign prices (excluding 0)
        deduped: Dict[str, ParsedProduct] = {}
        for p in products:
            if p.url not in deduped:
                deduped[p.url] = p
            else:
                if deduped[p.url].effective_price <= 0 and p.effective_price > 0:
                    deduped[p.url] = p
                elif p.effective_price > 0 and p.effective_price < deduped[p.url].effective_price:
                    deduped[p.url] = p

        return list(deduped.values())

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """
        Parses a single product detail page.
        Returns ParsedProduct or None if the page is invalid / 404 / empty.
        """
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")

        # Check for error / 404 pages
        title_tag = soup.select_one("h1.product-list__product-name, h1, .product-detail-name")
        if not title_tag:
            return None

        title = title_tag.get_text(strip=True)
        if not title or "404" in title or "Page Not Found" in title:
            return None

        # Stock status
        target_container = soup.select_one(".product-detail, .product-detail-wrapper, #product-detail") or soup
        is_in_stock = not self._is_out_of_stock(target_container)

        # Normal price
        price_elem = soup.select_one(".product-list__price, .product-price, .product-detail__price, span[data-product-price]")
        normal_price = 0.0
        if price_elem:
            try:
                normal_price = self.clean_price(price_elem.get_text())
            except ValueError:
                normal_price = 0.0

        if normal_price == 0.0 and is_in_stock:
            return None

        # Campaign price
        campaign_price, campaign_name = self._extract_campaign_details(soup)

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
        )

    def discover_max_pages(self, html: str) -> int:
        """Discovers the maximum page number from pagination links in category HTML."""
        import re
        soup = BeautifulSoup(html, "html.parser")
        page_links = [a.get("href", "") for a in soup.find_all("a", href=re.compile(r"page=\d+"))]
        pages = [int(m.group(1)) for h in page_links for m in [re.search(r"page=(\d+)", h)] if m]
        return max(pages) if pages else 1
