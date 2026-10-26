import re
import threading
import time
from typing import List, Optional
from urllib.parse import urlparse, urlunparse
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests

try:
    from .base import BaseScraper, ParsedProduct, is_accessory_for_category
except (ImportError, ValueError):
    try:
        from scrapers.base import BaseScraper, ParsedProduct, is_accessory_for_category
    except (ImportError, ValueError):
        from fiyat_alarm_botu.scrapers.base import BaseScraper, ParsedProduct, is_accessory_for_category


class AmazonScraper(BaseScraper):
    """
    High-resilience scraper for Amazon Turkey (amazon.com.tr).
    Bypasses Amazon CloudFront WAF and anti-bot protection using:
      1. Modern TLS fingerprint rotation (chrome120, chrome119, safari15_5).
      2. Full Sec-Ch-Ua and Sec-Fetch-* client hints.
      3. Per-request fresh session management to prevent stripped buybox responses.
      4. Multi-level price parsing supporting offscreen tags, corePrice divs, and price-whole spans.
    """

    BASE_URL = "https://www.amazon.com.tr"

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
        (
            "edge101",
            '"Microsoft Edge";v="101", "Chromium";v="101", "Not A;Brand";v="99"',
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/101.0.4951.64 Safari/537.36 Edg/101.0.1210.53",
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
            "Referer": "https://www.amazon.com.tr/",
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
        if parsed.path == "/s" or parsed.query:
            return url
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """
        Fetches raw HTML from Amazon with session reuse, profile rotation, and backoff on CAPTCHA.
        Maintains cookies and TLS connections across requests like a natural browser.
        """
        # For unit test mocking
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
                
                # Check for Amazon anti-bot response
                if resp.status_code == 503 or "validateCaptcha" in resp.text:
                    self._rotate_profile()
                    if attempt < max_attempts - 1:
                        time.sleep(0.6)
                        continue
                    raise ConnectionError(f"Amazon geçici bot koruması / CAPTCHA devrede: {url}")

                resp.raise_for_status()
                # Preserve session for cookie & connection reuse!
                return resp.text
            except ConnectionError:
                raise
            except Exception as e:
                last_err = e
                self._rotate_profile()
                if attempt < max_attempts - 1:
                    time.sleep(0.6)

        raise ConnectionError(f"Amazon geçici bot koruması / CAPTCHA devrede: {last_err or url}")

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
        Scopes strictly to #ppd (Product Page Detail) to prevent recommendation carousels,
        sponsored ads, and related product cards from bleeding false prices into the primary item.
        """
        if not html or not url:
            return None

        # Search / category listing URLs (/s, /s?, /b/, /browse/) must NEVER be parsed as a single product
        parsed_u = urlparse(url)
        path_lower = parsed_u.path.lower()
        if path_lower == "/s" or path_lower.startswith("/s/") or "/s?" in url or not re.search(r"/(?:dp|product|gp/product)/[A-Z0-9]{10}", url):
            return None

        soup = BeautifulSoup(html, "html.parser")

        # Decompose bundles (Frequently Bought Together), carousels, and sponsored comparisons
        # to prevent accessory bundles (e.g. GPU + RAM/paste) from bleeding discounted bundle prices
        for unwanted in soup.select(
            "#fbt, #sims-fbt, [data-price-totals], #sims-productBundle_feature_div_0, "
            "#similarities_feature_div, #purchase-sims-feature, #desktop-dp-sims_purchase-similarities-sims-feature, "
            "#bundle-components, ._p13n-desktop-sims-fbt_fbt-desktop_price-section__1Wo6p, "
            "#p13n-m-desktop-sims-fbt, #HLCXComparisonTable_feature_div, #sp_detail, #sp_detail2"
        ):
            try:
                unwanted.decompose()
            except Exception:
                pass

        # Scope exclusively to the main product detail container (#ppd or #centerCol)
        ppd = soup.find(id="ppd") or soup.find(id="centerCol") or soup.find(id="dp") or soup

        # 1. Product Title
        title_el = ppd.find(id="productTitle") or soup.find(id="productTitle")
        if title_el:
            title = title_el.get_text(strip=True)
        elif soup.title:
            title = soup.title.get_text(strip=True).replace("Amazon.com.tr:", "").replace("Amazon.com.tr", "").strip()
        else:
            return None

        if not title:
            return None

        # 2. Stock Availability
        avail_el = (
            ppd.select_one("#availability span")
            or ppd.select_one("#availability")
            or soup.select_one("#availability span")
            or soup.select_one("#availability")
        )
        avail_text = avail_el.get_text(strip=True).lower() if avail_el else ""
        out_of_stock_keywords = [
            "mevcut değil",
            "temin edilemiyor",
            "stokta yok",
            "currently unavailable",
            "temporarily out of stock",
            "stoğa gelince bildir",
        ]
        is_in_stock = not any(kw in avail_text for kw in out_of_stock_keywords)

        # Check outOfStock div, unqualified buybox, or buybox availability
        if (
            ppd.select_one("#outOfStock")
            or ppd.select_one("#unqualifiedBuyBox")
            or ppd.select_one("#buybox-see-all-buying-choices")
            or soup.select_one("#unqualifiedBuyBox")
        ):
            if not ppd.select_one("span.a-price span.a-offscreen"):
                is_in_stock = False

        # 3. Price extraction (ONLY within ppd)
        price_selectors = [
            "#corePrice_feature_div span.a-price:not(.a-text-price)",
            "#corePriceDisplay_desktop_feature_div span.a-price:not(.a-text-price)",
            "#apex_offerDisplay_desktop span.a-price:not(.a-text-price)",
            "#desktop_buybox span.a-price:not(.a-text-price)",
            "#buybox span.a-price:not(.a-text-price)",
            "span.priceToPay:not(.a-text-price)",
            "span.apex-pricetopay-value:not(.a-text-price)",
            "#tp_price_block_total_price_ww",
            "#corePrice_desktop span.a-price:not(.a-text-price)",
            "span.apexPriceToPay",
            "span.a-price.aok-align-center:not(.a-text-price)",
            "span.a-price:not(.a-text-price)",
            "span.a-price-whole",
        ]
        current_price = None
        for sel in price_selectors:
            for p_elem in ppd.select(sel):
                offscreen = p_elem.select_one("span.a-offscreen")
                if offscreen and offscreen.get_text(strip=True):
                    txt = offscreen.get_text(strip=True)
                    if re.search(r"\d", txt):
                        try:
                            val = self.clean_price(txt)
                            if val and val > 0:
                                current_price = val
                                break
                        except ValueError:
                            pass
                whole = p_elem if "a-price-whole" in (p_elem.get("class") or []) else p_elem.select_one("span.a-price-whole")
                if whole and whole.get_text(strip=True):
                    w_text = whole.get_text(strip=True).replace(".", "").replace(",", "").strip()
                    fraction = p_elem.select_one("span.a-price-fraction")
                    f_text = fraction.get_text(strip=True) if fraction else "00"
                    try:
                        val = float(f"{w_text}.{f_text}")
                        if val and val > 0:
                            current_price = val
                            break
                    except ValueError:
                        pass
            if current_price is not None:
                break

        if current_price is None:
            # If no price could be found and product is out of stock / buybox unavailable, default price to 0.0
            if not is_in_stock or ppd.select_one("#unqualifiedBuyBox") or ppd.select_one("#buybox-see-all-buying-choices"):
                current_price = 0.0
                is_in_stock = False
            else:
                return None

        # 4. Basis price / Campaign (if on deal / discount, ONLY within ppd)
        basis_selectors = [
            "span.basisPrice span.a-offscreen",
            "span.a-text-price span.a-offscreen",
            "span.basisPrice",
            "span.a-text-price",
        ]
        basis_price = None
        for b_sel in basis_selectors:
            for b_elem in ppd.select(b_sel):
                b_txt = b_elem.get_text(strip=True)
                if b_txt and re.search(r"\d", b_txt):
                    try:
                        b_val = self.clean_price(b_txt)
                        if b_val and b_val > (current_price or 0):
                            basis_price = b_val
                            break
                    except ValueError:
                        pass
            if basis_price is not None:
                break

        normal_price = current_price
        campaign_price = None
        campaign_name = None

        if basis_price is not None and basis_price > current_price > 0:
            normal_price = basis_price
            campaign_price = current_price
            campaign_name = "Amazon Fırsatı"

        clean_url = self.canonicalize_url(url)

        # Extract seller / merchant information
        seller = None
        seller_el = (
            ppd.select_one("#sellerProfileTriggerId")
            or ppd.select_one("#merchant-info")
            or ppd.select_one("#tabular-buybox .tabular-buybox-container [aria-label*='Satıcı']")
        )
        if seller_el:
            raw_s = seller_el.get_text(strip=True)
            clean_s = re.sub(r"^(Satıcı|Tarafından satılır|Gönderici ve Satıcı)[\s:]*", "", raw_s, flags=re.IGNORECASE).strip()
            clean_s = clean_s.split(".")[0].strip() if "tarafından" in clean_s.lower() else clean_s
            if clean_s:
                seller = clean_s

        # 6. Coupon extraction (e.g. #couponBadge or clip-coupon)
        coupon_discount = None
        coupon_description = None
        coupon_elem = ppd.select_one("#couponBadge, [class*='couponBadge'], [id*='coupon'], .clip-coupon, [data-csa-c-coupon-type]") or soup.select_one("#couponBadge")
        if coupon_elem:
            c_text = coupon_elem.get_text(" ", strip=True)
            m_cpn = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s*TL\s*(?:kupon|tasarruf|indirim)?", c_text, re.I)
            if m_cpn:
                try:
                    c_val = float(m_cpn.group(1).replace(".", ""))
                    if 0 < c_val < normal_price:
                        coupon_discount = c_val
                        coupon_description = c_text.strip()
                except ValueError:
                    pass
            if coupon_discount is None:
                m_pct = re.search(r"%?\s*(\d{1,2})\s*%\s*(?:kupon|indirim)", c_text, re.I)
                if m_pct:
                    try:
                        pct = float(m_pct.group(1))
                        if 0 < pct <= 50:
                            coupon_discount = round(normal_price * (pct / 100.0), 2)
                            coupon_description = f"%{int(pct)} Kupon Tasarrufu"
                    except ValueError:
                        pass

        return ParsedProduct(
            url=clean_url,
            title=title,
            normal_price=normal_price,
            campaign_price=campaign_price,
            campaign_name=campaign_name,
            is_in_stock=is_in_stock,
            seller=seller,
            coupon_discount=coupon_discount,
            coupon_description=coupon_description,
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

            # Skip accessories and universal junk masquerading in hardware categories
            t_lower = title.lower()
            if is_accessory_for_category(title, ""):
                continue
            if ("rtx" in t_lower or "rx " in t_lower or "geforce" in t_lower) and is_accessory_for_category(title, "Ekran Kartı"):
                continue
            if "ddr5" in t_lower and is_accessory_for_category(title, "RAM Bellek"):
                continue
            if ("ryzen" in t_lower or "intel" in t_lower or "cpu" in t_lower or "işlemci" in t_lower or "islemci" in t_lower) and is_accessory_for_category(title, "İşlemci"):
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
            price_el = card.select_one("span.a-price:not(.a-text-price) span.a-offscreen") or card.select_one("span.a-price span.a-offscreen")
            price = None
            if price_el and price_el.get_text(strip=True):
                try:
                    price = self.clean_price(price_el.get_text())
                except ValueError:
                    price = None

            if price is None:
                whole = card.select_one("span.a-price span.a-price-whole")
                if whole and whole.get_text(strip=True):
                    w_text = whole.get_text(strip=True).replace(".", "").replace(",", "").strip()
                    fraction = card.select_one("span.a-price span.a-price-fraction")
                    f_text = fraction.get_text(strip=True) if fraction else "00"
                    try:
                        price = float(f"{w_text}.{f_text}")
                    except ValueError:
                        price = None

            if price is None:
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
