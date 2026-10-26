from .base import BaseScraper, ParsedProduct
from .vatan import VatanScraper
from .teknosa import TeknosaScraper
from .mediamarkt import MediaMarktScraper
from .amazon import AmazonScraper
from .incehesap import IncehesapScraper
from .itopya import ItopyaScraper
from .gaming_gen import GamingGenScraper
from .tebilon import TebilonScraper
from .sinerji import SinerjiScraper

__all__ = [
    "BaseScraper",
    "ParsedProduct",
    "VatanScraper",
    "TeknosaScraper",
    "MediaMarktScraper",
    "AmazonScraper",
    "IncehesapScraper",
    "ItopyaScraper",
    "GamingGenScraper",
    "TebilonScraper",
    "SinerjiScraper",
]
