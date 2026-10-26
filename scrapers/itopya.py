"""
Itopya scraper module for Fiyat Alarm Botu v2.
Parses category pages (OEM paketler, GPU, Monitor, etc.) and individual product pages from itopya.com.
Supports auto-pagination detection (?pg=N) and stock tracking.
"""

import math
import re
from typing import List, Optional
from bs4 import BeautifulSoup
import requests

try:
    from .base import BaseScraper, ParsedProduct
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct


class ItopyaScraper(BaseScraper):
    """Scraper implementation for Itopya.com."""

    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    }

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        super().__init__(session=session)

    @staticmethod
    def clean_price(price_str: str) -> float:
        """Converts Turkish currency strings ('55.080,00 TL', '1.299,50 TL') into valid floats."""
        if not price_str:
            return 0.0
        cleaned = re.sub(r"[^\d,\.]", "", price_str)
        if not cleaned:
            return 0.0
        # TR format: 55.080,00 -> remove thousand dots, replace decimal comma with dot
        if "," in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        elif cleaned.count(".") > 1:
            parts = cleaned.split(".")
            cleaned = "".join(parts[:-1]) + "." + parts[-1]
        try:
            return float(cleaned)
        except ValueError:
            return 0.0

    @staticmethod
    def get_last_page(html: str, per_page: int = 20) -> int:
        """
        Calculates the maximum page number from Itopya's category HTML.
        Looks for '<span class=\"filter-text\">794 ürün bulundu</span>'.
        """
        m = re.search(r"(\d+)\s*[üÜuU]r[üÜuU]n\s+bulundu", html, re.IGNORECASE)
        if m:
            total_count = int(m.group(1))
            return max(1, math.ceil(total_count / per_page))
        return 1

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """
        Fetches category or product HTML with retry on transient network/timeout drops.
        If URL is an unpaginated Itopya category page, automatically checks total product
        count and fetches the last page (?pg=N) so that all accumulated products are retrieved.
        """
        req_headers = {**self.DEFAULT_HEADERS, **(headers or {})}
        
        last_err = None
        first_html = None
        for attempt in range(1, 3):
            try:
                resp = self.session.get(url, headers=req_headers, timeout=25)
                resp.raise_for_status()
                # If a specific product page redirected to homepage, it's not the product page
                if ("_u" in url or "_h" in url) and resp.url.rstrip("/") in ["https://www.itopya.com", "http://www.itopya.com"]:
                    return ""
                first_html = resp.text
                break
            except Exception as e:
                last_err = e
                if attempt < 2:
                    import time
                    time.sleep(1.5)

        if first_html is None:
            if last_err:
                raise last_err
            raise ConnectionError(f"İtopya sayfası yüklenemedi: {url}")

        # If it's a category listing and no 'pg=' parameter is specified:
        if ("itopya.com" in url and "pg=" not in url) and any(
            seg in url for seg in ["/oem-paketler", "_k", "/kategori", "/arama"]
        ):
            last_page = self.get_last_page(first_html)
            if last_page > 1:
                delimiter = "&" if "?" in url else "?"
                full_url = f"{url}{delimiter}pg={last_page}"
                try:
                    full_resp = self.session.get(full_url, headers=req_headers, timeout=30)
                    full_resp.raise_for_status()
                    return full_resp.text
                except Exception:
                    pass  # Fall back to first_html if full fetch fails

        return first_html

    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """
        Parses all product cards from Itopya category/listing HTML.
        Supports both OEM systems (oem-paketler) and standalone components.
        Extracts title, URL, price, campaign price, and in-stock / out-of-stock status.
        """
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []
        seen_urls = set()

        cards = soup.select(".product, .product-item, .mod-product, [data-urun-id]")

        for card in cards:
            # 1. URL extraction
            link_el = card.select_one("h1 a, a.image, a.title, a[href]")
            if not link_el or not link_el.get("href"):
                continue

            href = link_el["href"].strip()
            if not href or href == "#":
                continue

            if href.startswith("/"):
                prod_url = f"https://www.itopya.com{href}"
            elif href.startswith("http"):
                prod_url = href
            else:
                prod_url = f"https://www.itopya.com/{href}"

            # Deduplicate by URL within the page
            if prod_url in seen_urls:
                continue
            seen_urls.add(prod_url)

            # 2. Title extraction: prefer h2.eseoContainer (full specs), then a.title, then h1 a
            title_el = (
                card.select_one("h2.eseoContainer")
                or card.select_one("a.title")
                or card.select_one("h1 a")
                or card.select_one(".product-title, .title")
            )
            title = title_el.get_text(strip=True) if title_el else ""
            if not title:
                img_el = card.select_one("img[alt]")
                if img_el and img_el.get("alt"):
                    title = img_el["alt"].strip()
            if not title or any(k in title.lower() for k in ["gaming ürünler ve bilgisayar", "itopya: gaming", "bilgisayar bileşenlerinin yeni dünyası"]):
                continue

            # 3. Price & Stock extraction
            price_el = card.select_one(".product-price strong, .amount, .price strong, .price")
            price_str = price_el.get_text(strip=True) if price_el else ""
            current_price = self.clean_price(price_str)

            # Old / normal price extraction (if discounted)
            old_price_el = card.select_one(".old-price, .discount-price, strike, del, .first-price")
            old_price_str = old_price_el.get_text(strip=True) if old_price_el else ""
            old_price = self.clean_price(old_price_str)

            # Out of stock detection
            card_text = card.get_text().lower()
            is_out_of_stock = (
                current_price <= 0
                or "tükendi" in card_text
                or "stokta yok" in card_text
                or "haber ver" in card_text
            )

            is_in_stock = not is_out_of_stock

            if old_price > current_price and current_price > 0:
                normal_price = old_price
                campaign_price = current_price
                campaign_name = "İtopya İndirimli Fiyat"
            else:
                normal_price = current_price
                campaign_price = None
                campaign_name = None

            products.append(
                ParsedProduct(
                    url=prod_url,
                    title=title,
                    normal_price=normal_price,
                    campaign_price=campaign_price,
                    campaign_name=campaign_name,
                    is_in_stock=is_in_stock,
                )
            )

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """
        Parses single product detail page on Itopya.
        Extracts title, price, campaign price, and stock status.
        """
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")

        # Guard: Reject homepage if redirected or accidentally parsed
        if soup.select_one(".main-banner-slider, .loading-hero-banner"):
            return None

        title_el = (
            soup.select_one("h1.product-details-title")
            or soup.select_one("h1.urunad")
            or soup.select_one(".product-info h1")
            or soup.select_one("h2.eseoContainer")
            or soup.select_one(".product-title")
            or soup.select_one("h1")
        )
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title or any(k in title.lower() for k in ["gaming ürünler ve bilgisayar", "itopya: gaming", "bilgisayar bileşenlerinin yeni dünyası"]):
            return None

        price_el = soup.select_one(
            ".product-details__sidebar_newprice, .product-details__sidebar_price, .product-price strong, .price"
        )
        price_str = price_el.get_text(strip=True) if price_el else ""
        current_price = self.clean_price(price_str)

        # OEM package fallback (toplamFiyat in javascript or json-ld)
        if current_price <= 0 and ("_h" in url or "oem" in url.lower()):
            m = re.search(r'toplamFiyat\s*=\s*[\x27\x22]([\d.,]+)[\x27\x22]', html)
            if m:
                current_price = self.clean_price(m.group(1))
            if current_price <= 0:
                m_ld = re.search(r'\"price\"\s*:\s*\"([\d.,]+)\"', html)
                if m_ld:
                    current_price = self.clean_price(m_ld.group(1))

        old_price_el = soup.select_one(".old-price, strike, del, .first-price")
        old_price_str = old_price_el.get_text(strip=True) if old_price_el else ""
        old_price = self.clean_price(old_price_str)

        page_text = soup.get_text().lower()
        btn_el = soup.select_one(".sepeteEkle, .btn-detail-price")
        btn_text = btn_el.get_text().lower() if btn_el else ""

        is_out_of_stock = (
            current_price <= 0
            or "tükendi" in page_text
            or "stokta yok" in page_text
            or "gelince haber ver" in btn_text
        )
        is_in_stock = not is_out_of_stock

        if old_price > current_price and current_price > 0:
            normal_price = old_price
            campaign_price = current_price
            campaign_name = "İtopya İndirimli Fiyat"
        else:
            normal_price = current_price
            campaign_price = None
            campaign_name = None

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
        )
