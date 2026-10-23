"""
Base scraper definitions and shared data models for Fiyat Alarm Botu.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional
import urllib3
import warnings
import requests

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", category=urllib3.exceptions.InsecureRequestWarning)


@dataclass
class ParsedProduct:
    """Represents a product parsed from a retail website."""
    url: str
    title: str
    normal_price: float
    campaign_price: Optional[float] = None
    campaign_name: Optional[str] = None
    is_in_stock: bool = True

    @property
    def effective_price(self) -> float:
        """Returns campaign_price if present and > 0, otherwise normal_price."""
        if self.campaign_price is not None and self.campaign_price > 0:
            return self.campaign_price
        return self.normal_price


class BaseScraper(ABC):
    """Abstract base class for all store-specific scrapers."""

    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    }

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        self.session = session or requests.Session()

    def fetch_html(self, url: str, headers: Optional[dict] = None) -> str:
        """Fetches raw HTML string from a URL using configured headers."""
        req_headers = {**self.DEFAULT_HEADERS, **(headers or {})}
        resp = self.session.get(url, headers=req_headers, timeout=15)
        resp.raise_for_status()
        return resp.text

    @abstractmethod
    def parse_category_page(self, html: str) -> List[ParsedProduct]:
        """Parses a category or listing page HTML and returns all product cards."""
        raise NotImplementedError

    @abstractmethod
    def parse_product_page(self, html: str, url: str) -> Optional[ParsedProduct]:
        """Parses a single product detail page HTML and returns a ParsedProduct, or None if invalid."""
        raise NotImplementedError

    @abstractmethod
    def clean_price(self, price_str: str) -> float:
        """Cleans and parses a Turkish retail price string into float."""
        raise NotImplementedError
