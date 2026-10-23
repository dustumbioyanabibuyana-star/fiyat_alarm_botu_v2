from .base import BaseScraper, ParsedProduct
from .vatan import VatanScraper
from .teknosa import TeknosaScraper
from .mediamarkt import MediaMarktScraper
from .amazon import AmazonScraper

__all__ = [
    "BaseScraper",
    "ParsedProduct",
    "VatanScraper",
    "TeknosaScraper",
    "MediaMarktScraper",
    "AmazonScraper",
]
