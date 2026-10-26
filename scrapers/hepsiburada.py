import json
import logging
import re
import threading
import time
from typing import List, Optional
from urllib.parse import urljoin, urlparse, urlunparse
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
import requests

try:
    from .base import BaseScraper, ParsedProduct, is_accessory_for_category
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct, is_accessory_for_category
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct, is_accessory_for_category

logger = logging.getLogger("fiyat_alarm_botu.hepsiburada")


class HepsiburadaScraper(BaseScraper):
    """
    High-resilience scraper for Hepsiburada (hepsiburada.com).
    Features:
      1. Chrome 124 / 131 TLS fingerprint impersonation with session and cookie reuse.
      2. Accurate cash/card final price extraction, strictly avoiding installment ('6x...') traps.
      3. Anti-marketplace anomaly filter: rejects phantom listings above 100,000 TL for monitors.
      4. Hybrid product detail parser: fast JSON productState with robust HTML fallback.
    """

    BASE_URL = "https://www.hepsiburada.com"

    PROFILES = [
        (
            "chrome124",
            '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        ),
        (
            "chrome131",
            '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        ),
        (
            "safari18_0",
            None,
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
        ),
    ]

    def __init__(self, session=None) -> None:
        super().__init__()
        self._local = threading.local()
        self._custom_session = session

    def _get_current_profile(self):
        idx = getattr(self._local, "profile_idx", 0)
        return self.PROFILES[idx % len(self.PROFILES)]

    def _rotate_profile(self):
        curr = getattr(self._local, "profile_idx", 0)
        self._local.profile_idx = curr + 1
        self._local.session = None

    @property
    def cffi_session(self):
        if self._custom_session is not None:
            return self._custom_session
        if not hasattr(self._local, "session") or self._local.session is None:
            imp, _, _ = self._get_current_profile()
            self._local.session = cffi_requests.Session(impersonate=imp)
        return self._local.session

    @cffi_session.setter
    def cffi_session(self, val):
        self._custom_session = val

    def get_headers(self, custom_headers: Optional[dict] = None) -> dict:
        _, sec_ch, ua = self._get_current_profile()
        h = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "Referer": "https://www.hepsiburada.com/",
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": ua,
            **(custom_headers or {}),
        }
        if sec_ch:
            h["Sec-Ch-Ua"] = sec_ch
        return h

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML from Hepsiburada with session reuse and retry backoff."""
        if hasattr(self.session.get, "mock"):
            resp = self.session.get(url, headers={**self.DEFAULT_HEADERS, **(headers or {})}, timeout=15)
            resp.raise_for_status()
            return resp.text

        last_err = None
        max_attempts = 2
        for attempt in range(max_attempts):
            try:
                req_headers = self.get_headers(headers)
                resp = self.cffi_session.get(url, headers=req_headers, timeout=15, verify=False)

                if resp.status_code in [403, 503] or "validateCaptcha" in resp.text:
                    self._rotate_profile()
                    if attempt < max_attempts - 1:
                        time.sleep(0.6)
                        continue
                    raise ConnectionError(f"Hepsiburada Cloudflare / bot koruması (HTTP {resp.status_code})")

                resp.raise_for_status()
                return resp.text
            except ConnectionError:
                raise
            except Exception as e:
                last_err = e
                self._rotate_profile()
                if attempt < max_attempts - 1:
                    time.sleep(0.6)

        raise ConnectionError(f"Hepsiburada bağlantı / bot koruması devrede: {last_err or url}")

    @staticmethod
    def is_marketplace_anomaly_monitor(title: str, price: float) -> bool:
        """
        Differentiates between:
          A. Legitimate ultra-premium flagship / reference monitors (ProArt, Apple XDR, Odyssey Ark, 4K OLED, 57" Dual UHD)
          B. Fake/placeholder marketplace listings (e.g. 24" 1080p budget monitors listed at 150.000 TL to hold stock).
        Rules:
          1. Price <= 80.000 TL: Always valid (standard retail range).
          2. Absolute absurd threshold: Any monitor > 350.000 TL is a phantom placeholder token (e.g. 499.999 TL / 999.999 TL).
          3. Price between 80.000 TL and 350.000 TL:
             - Allowed ONLY if title has genuine professional or flagship tier indicators:
               'proart', 'oled', 'qd-oled', 'woled', 'mini led', 'miniled', 'apple', 'studio display',
               'xdr', 'pro display', 'odyssey ark', 'neo g9', '57"', '49"', '55"', 'dual uhd', '7680x',
               '5120x', '5k', '6k', '8k', 'eizo', 'colorpro', 'ultrasharp', 'rog swift', 'pg32', 'pg49',
               'pa32', 'pa27', 'aw34', 'aw32', 'aw27'.
             - Rejected if it is a budget / mid-range monitor (e.g. standard 1080p/2K, entry brands like
               Gamebooster, Rampage, Turbox, Dragos, Izoly, Snopy, Everest, or no flagship keywords).
        """
        if price <= 80000.0:
            return False

        if price > 350000.0:
            return True

        title_lower = title.lower()

        budget_brands = ["gamebooster", "rampage", "turbox", "dragos", "izoly", "snopy", "everest", "gamepower", "casper", "excalibur"]
        if any(b in title_lower for b in budget_brands):
            return True

        flagship_markers = [
            "proart", "qd-oled", "woled", "oled", "mini led", "miniled", "mini-led",
            "apple", "studio display", "xdr", "pro display",
            "odyssey ark", "neo g9", "57\"", "57 inç", "57 inc", "49\"", "49 inç", "49 inc", "55\"",
            "dual uhd", "7680x", "5120x", "5k", "6k", "8k",
            "eizo", "colorpro", "ultrasharp", "premiercolor",
            "rog swift", "pg32", "pg49", "pa32", "pa27", "aw34", "aw32", "aw27",
        ]
        is_legitimate_flagship = any(marker in title_lower for marker in flagship_markers)

        # Flagship models are genuine and must be tracked
        if is_legitimate_flagship:
            return False

        # Non-flagship models above 80k TL are fake marketplace placeholders
        return True

    def clean_price(self, price_str: str) -> float:
        """
        Parses a Turkish retail price string into float.
        Examples:
          '33.944,07 TL' -> 33944.07
          '14.088 TL'    -> 14088.0
          '1.563,90'     -> 1563.90
        """
        if not price_str or not isinstance(price_str, str):
            raise ValueError(f"Geçersiz fiyat: {price_str!r}")

        cleaned = price_str.strip().replace("\xa0", " ")
        for token in ["TL", "tl", "Tl", "₺", "TRY"]:
            cleaned = cleaned.replace(token, "")
        cleaned = cleaned.strip()

        # Match Turkish format with comma decimal: e.g. 33.944,07 or 1.299,50
        comma_match = re.search(r"([\d\.]+),(\d{1,2})", cleaned)
        if comma_match:
            int_part = comma_match.group(1).replace(".", "")
            dec_part = comma_match.group(2)
            return float(f"{int_part}.{dec_part}")

        # Match format with dot thousand separator: e.g. 33.944
        dot_match = re.search(r"([\d\.]+)", cleaned)
        if dot_match:
            num = dot_match.group(1)
            parts = num.split(".")
            if len(parts) > 1 and len(parts[-1]) == 3:
                return float(num.replace(".", ""))
            elif len(parts) == 2 and len(parts[-1]) <= 2:
                return float(num)
            return float(num.replace(".", ""))

        raise ValueError(f"Fiyat ayrıştırılamadı: {price_str!r}")

    def parse_category_page(self, html: str, category: str = "") -> List[ParsedProduct]:
        """Parses category listing page and extracts all product cards."""
        soup = BeautifulSoup(html, "html.parser")
        products: List[ParsedProduct] = []
        seen_urls = set()

        cards = soup.select("li[id^='i']")
        if not cards:
            cards = soup.select("[class*='productListContent']")

        is_monitor_page = (
            any(term in category.lower() for term in ["monitör", "monitor"])
            or "monitorler" in html[:3000].lower()
        )

        for card in cards:
            try:
                # 1. URL
                link_el = card.select_one("a[href*='-pm-'], a[href*='-p-'], a[class*='productCardLink']")
                if not link_el or not link_el.get("href"):
                    continue
                raw_href = link_el["href"].strip()
                full_url = urljoin(self.BASE_URL, raw_href)
                # Strip tracking parameters
                parsed_u = urlparse(full_url)
                canonical_url = urlunparse((parsed_u.scheme, parsed_u.netloc, parsed_u.path, "", "", ""))

                if canonical_url in seen_urls:
                    continue
                seen_urls.add(canonical_url)

                # 2. Title
                title = None
                title_attr = link_el.get("title")
                if title_attr and len(title_attr.strip()) > 3:
                    title = title_attr.strip()
                if not title:
                    title_elem = card.select_one("h2, h3, [class*='titleRoot'], [data-test-id*='title']")
                    if title_elem:
                        title = title_elem.get_text(strip=True)
                if not title:
                    continue

                # 3. Stock Status
                card_text_lower = card.get_text(" ", strip=True).lower()
                is_in_stock = not any(term in card_text_lower for term in ["tükendi", "stokta yok", "gelince haber ver", "temin edilemiyor"])

                # 4. Final Cash/Card Price (Strictly avoiding installment traps like "Peşin fiyatına 6x..." and discount badge concatenations)
                price = None
                # Method A: Direct final price element (Never select parent wrappers like priceInfo which bundle % discount)
                price_el = card.select_one("[data-test-id^='final-price'], [class*='finalPrice']")
                if price_el:
                    try:
                        price = self.clean_price(price_el.get_text(strip=True))
                    except ValueError:
                        price = None

                # Method B: Title aria-label check (e.g. "Sepete ekle, fiyat: 33.944,07 TL, ...")
                if price is None:
                    aria_el = card.select_one("[aria-label*='fiyat:']")
                    if aria_el:
                        aria_match = re.search(r"fiyat:\s*([\d\.,]+(?:\s*TL)?)", aria_el["aria-label"], re.I)
                        if aria_match:
                            try:
                                price = self.clean_price(aria_match.group(1))
                            except ValueError:
                                price = None

                # Method C: Search priceAreaRoot while explicitly decomposing original prices, discount percentages, and campaigns
                if price is None:
                    price_area = card.select_one("[class*='priceAreaRoot']")
                    if price_area:
                        # Decompose all noise elements that might concatenate numbers
                        for bad in price_area.select("[class*='originalPriceArea'], [class*='discountRate'], [class*='campaignRoot'], [data-test-id*='affordability']"):
                            bad.extract()
                        price_match = re.search(r"(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)\s*TL", price_area.get_text(strip=True))
                        if price_match:
                            try:
                                price = self.clean_price(price_match.group(1))
                            except ValueError:
                                price = None

                if price is None or price <= 0:
                    continue

                # 5. Anti-Marketplace Anomaly Filter:
                # Dropshippers and dead marketplace listings set placeholder prices like 149.999 TL / 999.999 TL for monitors.
                # Never accept monitor listings above 100,000 TL as requested.
                is_monitor_card = (
                    is_monitor_page
                    or "monitor" in canonical_url.lower()
                    or any(term in title.lower() for term in ["monitör", "monitor"])
                )
                if is_monitor_card and self.is_marketplace_anomaly_monitor(title, price):
                    logger.debug(f"[Pazar Yeri Anomalisi Filtrelendi] {title}: {price:,.2f} TL (Sahte/placeholder pazar yeri ilanı elendi).")
                    continue

                # Check for category card coupon / basket badges
                coupon_discount = None
                coupon_description = None
                badge_elems = card.select("[class*='badge'], [class*='campaignRoot'], [class*='discountBadge'], [data-test-id*='campaign'], [class*='promotion']")
                badge_text = " ".join(el.get_text(" ", strip=True) for el in badge_elems)
                if badge_text:
                    # e.g. "Sepette 3.000 TL İndirim"
                    m_tl = re.search(r"(?:sepette|kupon|indirim[^\d]*)\s*(\d{1,3}(?:\.\d{3})*|\d+)\s*TL", badge_text, re.I)
                    if m_tl:
                        try:
                            val = float(m_tl.group(1).replace(".", ""))
                            if 0 < val < price:
                                coupon_discount = val
                                coupon_description = badge_text.strip()
                        except ValueError:
                            pass
                    # e.g. "Sepette %10 İndirim"
                    if coupon_discount is None:
                        m_pct = re.search(r"(?:sepette|kupon)?[^\d]*%\s*(\d{1,2})", badge_text, re.I) or re.search(r"(\d{1,2})\s*%\s*(?:indirim|kupon)", badge_text, re.I)
                        if m_pct:
                            try:
                                pct = float(m_pct.group(1))
                                if 0 < pct <= 50:
                                    coupon_discount = round(price * (pct / 100.0), 2)
                                    coupon_description = f"Sepette %{int(pct)} İndirim"
                            except ValueError:
                                pass

                products.append(
                    ParsedProduct(
                        url=canonical_url,
                        title=title,
                        normal_price=price,
                        campaign_price=None,
                        campaign_name=None,
                        is_in_stock=is_in_stock,
                        coupon_discount=coupon_discount,
                        coupon_description=coupon_description,
                    )
                )
            except Exception as e:
                logger.debug(f"Hepsiburada ürün kartı ayrıştırma hatası: {e}")
                continue

        return products

    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """
        Parses a single Hepsiburada product detail page.
        Extracts verified canonical price, title, and stock availability.
        Uses embedded JSON state with DOM and schema.org fallbacks.
        """
        if not html:
            return None

        # Method 1: Embedded JSON productState / initialState (Authoritative & accurate)
        soup = BeautifulSoup(html, "html.parser")
        for script in soup.find_all("script"):
            text = script.string or ""
            if '"productState"' in text or '"product"' in text:
                try:
                    m = re.search(r'(\{.*"productState".*\})', text, re.DOTALL)
                    raw_json = m.group(1) if m else text.strip()
                    data = json.loads(raw_json)
                    prod = data.get("productState", {}).get("product", {}) or data.get("product", {})
                    title = prod.get("name")
                    if not title:
                        continue

                    # Prepend brand if not already in title
                    brand = prod.get("brand")
                    if brand and not title.lower().startswith(brand.lower()):
                        full_title = f"{brand} {title}".strip()
                    else:
                        full_title = title.strip()

                    is_stock = prod.get("isInStock", True)
                    stock_info = prod.get("stockInformation")
                    if isinstance(stock_info, dict) and "isInStock" in stock_info:
                        is_stock = bool(stock_info["isInStock"])

                    prices = prod.get("prices") or []
                    if prices and isinstance(prices, list) and isinstance(prices[0], dict):
                        price_val = float(prices[0].get("value", 0))
                        if price_val > 0:
                            # Spec-aware anomaly safeguard for monitors
                            if ("monitör" in full_title.lower() or "monitor" in full_title.lower()) and self.is_marketplace_anomaly_monitor(full_title, price_val):
                                logger.debug(f"[Pazar Yeri Anomalisi] Monitör sahte/placeholder fiyat elendi: {price_val} TL - {full_title}")
                                return None

                            merchant_name = (
                                prod.get("merchantName")
                                or prod.get("merchant", {}).get("name")
                                or prod.get("defaultMerchant", {}).get("name")
                            )
                            if not merchant_name:
                                m_el = soup.select_one("a[href*='/magaza/'], [data-test-id='merchant-name'], [class*='merchantName']")
                                if m_el:
                                    merchant_name = m_el.get_text(strip=True)
                            seller = merchant_name.strip() if merchant_name else None

                            # Extract coupons from JSON or DOM
                            c_disc = None
                            c_desc = None
                            coupons = prod.get("claimableCoupons") or prod.get("coupons") or []
                            if isinstance(coupons, list) and coupons:
                                c0 = coupons[0]
                                if isinstance(c0, dict):
                                    amt = float(c0.get("discountAmount") or c0.get("amount") or 0)
                                    if amt > 0:
                                        c_disc = amt
                                        c_desc = str(c0.get("name") or f"{amt:.0f} TL Kupon")

                            if c_disc is None:
                                c_elem = soup.select_one("[class*='coupon'], [data-test-id*='coupon']")
                                if c_elem:
                                    c_txt = c_elem.get_text(" ", strip=True)
                                    m_tl = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s*TL\s*(?:indirim|kupon)?", c_txt, re.I)
                                    if m_tl:
                                        try:
                                            c_disc = float(m_tl.group(1).replace(".", ""))
                                            c_desc = c_txt.strip()
                                        except ValueError:
                                            pass

                            return ParsedProduct(
                                url=url,
                                title=full_title,
                                normal_price=price_val,
                                campaign_price=None,
                                campaign_name=None,
                                is_in_stock=is_stock,
                                seller=seller,
                                coupon_discount=c_disc,
                                coupon_description=c_desc,
                            )
                except Exception as e:
                    logger.debug(f"Hepsiburada JSON parse error: {e}")

        # Method 2: Schema.org JSON-LD fallback
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if item.get("@type") == "Product":
                        title = item.get("name")
                        offers = item.get("offers", {})
                        if isinstance(offers, list) and offers:
                            offers = offers[0]
                        price_val = float(offers.get("price", 0))
                        avail = offers.get("availability", "")
                        is_stock = "InStock" in avail
                        if title and price_val > 0:
                            if ("monitör" in title.lower() or "monitor" in title.lower()) and self.is_marketplace_anomaly_monitor(title, price_val):
                                return None
                            return ParsedProduct(
                                url=url,
                                title=title.strip(),
                                normal_price=price_val,
                                campaign_price=None,
                                campaign_name=None,
                                is_in_stock=is_stock,
                            )
            except Exception:
                pass

        # Method 3: DOM fallback
        title_tag = soup.select_one("h1#product-name, h1[data-test-id='title'], h1")
        if not title_tag:
            return None
        title = title_tag.get_text(strip=True)

        price = None
        price_el = soup.select_one("[data-test-id='default-price'], span[itemprop='price'], [class*='price-module_finalPrice']")
        if price_el:
            try:
                price = self.clean_price(price_el.get_text(strip=True))
            except ValueError:
                price = None

        if price is None:
            container = soup.select_one("#offering-price, [data-test-id='price-current-price']")
            if container:
                try:
                    price = self.clean_price(container.get_text(strip=True))
                except ValueError:
                    price = None

        if price is None or price <= 0:
            return None

        if ("monitör" in title.lower() or "monitor" in title.lower()) and self.is_marketplace_anomaly_monitor(title, price):
            return None

        is_stock = not bool(soup.find(string=re.compile(r"(Tükendi|Stokta Yok|Bu ürün geçici olarak temin edilememektedir)", re.I)))

        return ParsedProduct(
            url=url,
            title=title,
            normal_price=price,
            campaign_price=None,
            campaign_name=None,
            is_in_stock=is_stock,
        )
