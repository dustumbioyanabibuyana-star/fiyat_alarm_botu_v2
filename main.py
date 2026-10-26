"""
Main Engine and Scheduler for Fiyat Alarm Botu.
Coordinates scraping cycles, baseline seeding, price drop detection,
restock alerts, Telegram notifications, and continuous polling loops.
"""

import argparse
import asyncio
import logging
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import urlparse
import warnings
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", category=urllib3.exceptions.InsecureRequestWarning)

# Ensure repository root is in sys.path so scripts can be run from any directory
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import yaml

if __package__:
    from .database import Database
    from .notifier import TelegramNotifier
    from .telegram_bot import TelegramBotService
    from .discord_notifier import DiscordNotifier
    from .scrapers.base import ParsedProduct, is_accessory_for_category, is_pure_cpu
    from .scrapers.vatan import VatanScraper
    from .scrapers.teknosa import TeknosaScraper
    from .scrapers.mediamarkt import MediaMarktScraper
    from .scrapers.amazon import AmazonScraper
    from .scrapers.incehesap import IncehesapScraper
    from .scrapers.itopya import ItopyaScraper
    from .scrapers.gaming_gen import GamingGenScraper
    from .scrapers.tebilon import TebilonScraper
    from .scrapers.sinerji import SinerjiScraper
    from .scrapers.hepsiburada import HepsiburadaScraper
else:
    from database import Database
    from notifier import TelegramNotifier
    from telegram_bot import TelegramBotService
    from discord_notifier import DiscordNotifier
    from scrapers.base import ParsedProduct, is_accessory_for_category, is_pure_cpu
    from scrapers.vatan import VatanScraper
    from scrapers.teknosa import TeknosaScraper
    from scrapers.mediamarkt import MediaMarktScraper
    from scrapers.amazon import AmazonScraper
    from scrapers.incehesap import IncehesapScraper
    from scrapers.itopya import ItopyaScraper
    from scrapers.gaming_gen import GamingGenScraper
    from scrapers.tebilon import TebilonScraper
    from scrapers.sinerji import SinerjiScraper
    from scrapers.hepsiburada import HepsiburadaScraper

logger = logging.getLogger("fiyat_alarm_botu.main")


def _resolve_file_path(candidate: Optional[str], default_filename: str) -> str:
    """
    Robust path resolver.
    If candidate is explicitly specified (not None and not a default placeholder), respects candidate.
    Otherwise searches cwd, script directory, subfolder, and parent.
    """
    if candidate:
        if os.path.exists(candidate):
            return str(Path(candidate).resolve())
        # If candidate is a custom path (e.g. from tests or CLI), respect it
        if candidate not in (f"fiyat_alarm_botu/{default_filename}", default_filename):
            return candidate

    # Try default_filename in current working directory
    if os.path.exists(default_filename):
        return str(Path(default_filename).resolve())

    # Try in script directory
    script_dir = Path(__file__).resolve().parent
    script_path = script_dir / default_filename
    if script_path.exists():
        return str(script_path.resolve())

    # Try in subfolder 'fiyat_alarm_botu'
    sub_path = script_dir / "fiyat_alarm_botu" / default_filename
    if sub_path.exists():
        return str(sub_path.resolve())

    # Try in parent directory
    parent_path = script_dir.parent / default_filename
    if parent_path.exists():
        return str(parent_path.resolve())

    return candidate or default_filename


class ColoredConsoleFormatter(logging.Formatter):
    """
    High-visibility, terminal-friendly colored log formatter.
    Highlights price drops in bold bright green, store badges in brand colors,
    warnings in yellow, errors in red, and formats cycle statistics cleanly
    to eliminate console clutter.
    """
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    GRAY = "\033[90m"
    GREEN = "\033[92m"
    CYAN = "\033[96m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    WHITE = "\033[97m"
    BLUE = "\033[94m"

    STORE_COLORS = {
        "[Vatan]": CYAN,
        "[Amazon]": YELLOW,
        "[MediaMarkt]": RED,
        "[Teknosa]": MAGENTA,
        "[İncehesap]": BLUE,
        "[İtopya]": GREEN,
        "[Hepsiburada]": YELLOW,
        "[Gaming.gen.tr]": MAGENTA,
        "[Tebilon]": CYAN,
        "[Sinerji]": BLUE,
    }

    def __init__(self, use_color: bool = True) -> None:
        super().__init__()
        self.use_color = use_color and not os.environ.get("NO_COLOR")

    def format(self, record: logging.LogRecord) -> str:
        record_time = self.formatTime(record, "%H:%M:%S")
        raw_msg = record.getMessage()

        if not self.use_color:
            lvl_tag = f"[{record.levelname}]"
            return f"[{record_time}] {lvl_tag} {raw_msg}"

        # Banners and dividers
        if raw_msg.startswith("===") or raw_msg.startswith("---"):
            return f"{self.BLUE}{raw_msg}{self.RESET}"
        if "Tarama Döngüsü #" in raw_msg or "Tarama Dongusu #" in raw_msg:
            return f"{self.BOLD}{self.WHITE}{raw_msg}{self.RESET}"
        if ("Döngü #" in raw_msg or "Dongu #" in raw_msg or "DÖNGÜ #" in raw_msg) and ("tamamlandı" in raw_msg or "tamamlandi" in raw_msg or "TAMAMLANDI" in raw_msg):
            return f"{self.BOLD}{self.GREEN}{raw_msg}{self.RESET}"
        if "Tarama Süresi" in raw_msg or "Tarama Suresi" in raw_msg:
            return f"{self.BOLD}{self.CYAN}{raw_msg}{self.RESET}"

        msg = raw_msg
        # Store badge coloring
        for tag, col in self.STORE_COLORS.items():
            if tag in msg:
                msg = msg.replace(tag, f"{self.BOLD}{col}{tag}{self.RESET}")

        # Price drop alert highlight (Bold Bright Green)
        is_discount = any(
            k in msg
            for k in [
                "[Fiyat Düştü]",
                "[FIYAT DUSTU]",
                "[FİYAT DÜŞTÜ]",
                "[İndirim]",
                "[INDIRIM]",
            ]
        )
        is_restock = any(
            k in msg
            for k in ["[Stok Geldi]", "[STOK GELDI]", "[STOK GELDİ]"]
        )

        if is_discount:
            msg = f"{self.BOLD}{self.GREEN}>>> {msg}{self.RESET}"
        elif is_restock:
            msg = f"{self.BOLD}{self.GREEN}+++ {msg}{self.RESET}"

        # Level indicator
        if record.levelno >= logging.ERROR:
            lvl_tag = f"{self.BOLD}{self.RED}[HATA]{self.RESET}"
            msg = f"{self.RED}{msg}{self.RESET}"
        elif record.levelno >= logging.WARNING:
            lvl_tag = f"{self.BOLD}{self.YELLOW}[UYARI]{self.RESET}"
        else:
            lvl_tag = f"{self.GRAY}[BİLGİ]{self.RESET}"

        return f"{self.GRAY}[{record_time}]{self.RESET} {lvl_tag} {msg}"


class ConsoleDashboard:
    """
    Manages single-line in-place progress and high-visibility event logging.
    Keeps repetitive scanning progress on a single dynamic line instead of
    scrolling dozens of identical lines, while printing prominent highlighted
    cards when discounts or restocks are found.
    """
    RESET = "\033[0m"
    BOLD = "\033[1m"
    GRAY = "\033[90m"
    GREEN = "\033[92m"
    CYAN = "\033[96m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    WHITE = "\033[97m"
    BLUE = "\033[94m"

    STORE_COLORS = {
        "Vatan": CYAN,
        "Amazon": YELLOW,
        "MediaMarkt": RED,
        "Teknosa": MAGENTA,
        "İncehesap": BLUE,
        "İtopya": GREEN,
        "Hepsiburada": YELLOW,
        "Gaming.gen.tr": MAGENTA,
        "Tebilon": CYAN,
        "Sinerji": BLUE,
    }

    def __init__(self, is_interactive: Optional[bool] = None) -> None:
        self.is_interactive = sys.stdout.isatty() if is_interactive is None else is_interactive
        self._last_line_len = 0
        self.last_duration: float = 0.0

    def update_progress(self, store: str, target_name: str, current: int, total: int, product_count: int) -> None:
        if not self.is_interactive:
            return
        pct = int((current / total) * 100) if total > 0 else 0
        col = self.STORE_COLORS.get(store, self.WHITE)
        bar_len = 14
        filled = int(bar_len * current / total) if total > 0 else 0
        bar = "=" * filled + "-" * (bar_len - filled)
        line = f"[*] {self.BOLD}{col}[{store}]{self.RESET} [{bar}] %{pct:2d} ({current}/{total}) {target_name[:25]} | DB: {product_count} ürün"
        padding = " " * max(0, self._last_line_len - len(line))
        sys.stdout.write(f"\r{line}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(line)

    def clear_progress(self) -> None:
        if self.is_interactive and self._last_line_len > 0:
            sys.stdout.write("\r" + " " * (self._last_line_len + 5) + "\r")
            sys.stdout.flush()
            self._last_line_len = 0

    def log_banner(self, text: str) -> None:
        self.clear_progress()
        border = "=" * 72
        logger.info(border)
        logger.info(text)
        logger.info(border)

    def log_price_drop(
        self,
        title: str,
        store: str,
        old_price: float,
        new_price: float,
        saving: float,
        pct: float,
        url: str,
    ) -> None:
        self.clear_progress()
        border = "=" * 72
        if self.is_interactive:
            print(f"\n{self.BOLD}{self.GREEN}{border}")
            print(f">>> [FİYAT DÜŞTÜ] {title}")
            print(f"    Mağaza : {store}")
            print(f"    Fiyat  : {old_price:,.2f} TL -> {new_price:,.2f} TL (-{saving:,.2f} TL | %{pct:.1f} İndirim!)")
            print(f"    Link   : {url}")
            print(f"{border}{self.RESET}\n")
        logger.info(
            f"[FİYAT DÜŞTÜ] {title}: {old_price:.2f} TL -> {new_price:.2f} TL "
            f"(-{saving:.2f} TL, %{pct:.1f})"
        )

    def log_restock(self, title: str, store: str, price: float, url: str) -> None:
        self.clear_progress()
        border = "-" * 72
        if self.is_interactive:
            print(f"\n{self.BOLD}{self.GREEN}{border}")
            print(f"+++ [STOK GELDİ] {title} ({price:,.2f} TL) - {store}")
            print(f"    Link: {url}")
            print(f"{border}{self.RESET}\n")
        logger.info(f"[STOK GELDİ] {title} ({price:.2f} TL) - {store}")

    def log_warning(self, text: str) -> None:
        self.clear_progress()
        logger.warning(text)

    def log_error(self, text: str) -> None:
        self.clear_progress()
        logger.error(text)

    def log_cycle_summary(
        self,
        cycle_num: int,
        elapsed: float,
        products: int,
        drops: int,
        errors: int,
    ) -> None:
        self.last_duration = elapsed
        self.clear_progress()
        border = "=" * 72
        logger.info(border)
        logger.info(f"✔ DÖNGÜ #{cycle_num} TAMAMLANDI")
        logger.info(f"⏱️  Tarama Süresi : {elapsed:.1f} saniye")
        logger.info(f"📦  Taranan Ürün  : {products} adet")
        logger.info(f"💥  Fiyat Düşüşü  : {drops} adet")
        logger.info(f"⚠️  Hata Sayısı   : {errors} adet")
        logger.info(border)

    def countdown_tick(self, remaining: int) -> None:
        """Renders an in-place single tick of the countdown timer."""
        if not self.is_interactive:
            return
        last_dur_str = f"[Son Tarama: {self.last_duration:.1f} sn] " if self.last_duration > 0 else ""
        line = f"{self.GRAY}{last_dur_str}[Bekleniyor] Sonraki taramaya {remaining} saniye... (Durdurmak için Ctrl+C){self.RESET}"
        padding = " " * max(0, self._last_line_len - len(line))
        sys.stdout.write(f"\r{line}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(line)

    def print_inline(self, text: str) -> None:
        """Prints text in-place on the current terminal line."""
        if not self.is_interactive:
            return
        padding = " " * max(0, self._last_line_len - len(text))
        sys.stdout.write(f"\r{text}{padding}")
        sys.stdout.flush()
        self._last_line_len = len(text)

    def countdown(
        self,
        seconds: int,
        check_reload_fn: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        if not self.is_interactive:
            if check_reload_fn:
                changed = check_reload_fn()
                if changed:
                    sys.exit(42)
            time.sleep(seconds)
            return

        for remaining in range(seconds, 0, -1):
            if check_reload_fn:
                changed = check_reload_fn()
                if changed:
                    self.clear_progress()
                    self.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)
            self.countdown_tick(remaining)
            time.sleep(1)
        self.clear_progress()


class PriceTrackerEngine:
    """Core tracking engine that runs periodic scraping cycles and triggers Telegram notifications."""

    def __init__(
        self,
        config_path: str = "config.yaml",
        db_path: Optional[str] = None,
        db: Optional[Database] = None,
        scraper: Optional[Any] = None,
        notifier: Optional[TelegramNotifier] = None,
        ui: Optional[ConsoleDashboard] = None,
    ) -> None:
        self.config_path = _resolve_file_path(config_path, "config.yaml")
        self._load_config(self.config_path)
        self.ui = ui if ui is not None else ConsoleDashboard()
        self.last_cycle_duration: float = 0.0
        self.current_cycle: int = 0

        # Database initialization
        if db is not None:
            self.db = db
            self.db.init_db()
        else:
            final_db_path = _resolve_file_path(db_path, "price_tracker.db")
            self.db = Database(final_db_path)
            self.db.init_db()

        # Scraper initialization
        self.custom_scraper = scraper
        self.scraper = scraper or VatanScraper()
        self.vatan_scraper = self.scraper
        self.teknosa_scraper = TeknosaScraper()
        self.mediamarkt_scraper = MediaMarktScraper()
        self.amazon_scraper = AmazonScraper()
        self.incehesap_scraper = IncehesapScraper()
        self.itopya_scraper = ItopyaScraper()
        self.gaming_gen_scraper = GamingGenScraper()
        self.tebilon_scraper = TebilonScraper()
        self.sinerji_scraper = SinerjiScraper()
        self.hepsiburada_scraper = HepsiburadaScraper()

        # Notifier initialization
        if notifier is not None:
            self.notifier = notifier
        else:
            self.notifier = TelegramNotifier(
                bot_token=self.telegram_bot_token,
                chat_id=self.telegram_chat_id,
            )

        # Discord Webhook Notifier
        self.discord_notifier = DiscordNotifier(
            webhook_url=getattr(self, "discord_webhook_url", ""),
            enabled=getattr(self, "discord_enabled", False),
        )

        # Web Dashboard Background Service
        self.dashboard_thread = None
        if getattr(self, "dashboard_enabled", False):
            try:
                if __package__:
                    from .web_dashboard import start_dashboard_background
                else:
                    from web_dashboard import start_dashboard_background
                self.dashboard_thread = start_dashboard_background(
                    db=self.db,
                    engine=self,
                    host=self.dashboard_host,
                    port=self.dashboard_port,
                )
            except Exception as e:
                logger.debug(f"Web paneli başlatılamadı: {e}")

        # Telegram interactive service (Phase 2 Two-Way Bot)
        self.telegram_bot = TelegramBotService(
            notifier=self.notifier,
            db=self.db,
            engine=self,
        )

        # Merge dynamically added targets from database
        try:
            custom_targets = self.db.get_custom_targets()
            existing_urls = {p.get("url") if isinstance(p, dict) else str(p) for p in self.products}
            for ct in custom_targets:
                if ct["url"] not in existing_urls:
                    self.products.append({
                        "url": ct["url"],
                        "category": ct.get("category") or "Özel Takip",
                        "notify_restock": True,
                    })
                    existing_urls.add(ct["url"])
                    if ct.get("target_price"):
                        self.target_alerts.append({
                            "keyword": ct["url"].split("/")[-1].replace(".html", "").replace("-", " "),
                            "max_price": float(ct["target_price"]),
                            "label": "Kullanıcı Hedefi",
                        })
        except Exception as e:
            logger.debug(f"Özel takip hedefleri yüklenirken hata: {e}")

        # Determine baseline status: if DB has 0 products, first run is a baseline seeding run
        existing_products = self.db.get_all_products()
        self.is_baseline_run = len(existing_products) == 0

        if self.is_baseline_run:
            logger.info(
                "Veritabanı boş: İlk tarama taban fiyat (baseline seeding) olarak işaretlendi. "
                "Telegram yeni ürün bildirimleri spam önleme amacıyla sessize alındı."
            )
        else:
            logger.info(
                f"Veritabanında kayıtlı {len(existing_products)} ürün bulundu. Normal izleme modu aktif."
            )

        # Initialize file watcher for hot-reloading
        self._init_file_watcher()

    def _init_file_watcher(self) -> None:
        """Initializes file modification timestamps for hot-reloading."""
        self._watched_files: Dict[str, float] = {}
        try:
            base_dir = Path(__file__).resolve().parent
            candidates = [
                base_dir / "config.yaml",
                base_dir / "requirements.txt",
            ]
            candidates.extend(base_dir.glob("*.py"))
            scrapers_dir = base_dir / "scrapers"
            if scrapers_dir.exists():
                candidates.extend(scrapers_dir.glob("*.py"))

            if hasattr(self, "config_path") and self.config_path:
                candidates.append(Path(self.config_path).resolve())

            for p in candidates:
                if p.is_file() and not p.name.startswith(("_test_", "tmp", ".")):
                    try:
                        self._watched_files[str(p.resolve())] = p.stat().st_mtime
                    except Exception:
                        pass
        except Exception as e:
            logger.debug(f"File watcher initialization error: {e}")

    def check_for_code_changes(self) -> Optional[str]:
        """
        Checks if any watched source file or config has been modified.
        Returns the filename if modified, otherwise None.
        """
        if not hasattr(self, "_watched_files") or not self._watched_files:
            return None

        for path_str, last_mtime in list(self._watched_files.items()):
            p = Path(path_str)
            if not p.exists():
                continue
            try:
                curr_mtime = p.stat().st_mtime
                if curr_mtime - last_mtime > 0.1:
                    return p.name
            except Exception:
                pass
        return None

    def _get_product_count(self) -> int:
        """Returns total count of products in the database using high-speed SQL count."""
        try:
            if hasattr(self.db, "get_product_count"):
                return self.db.get_product_count()
            return len(self.db.get_all_products())
        except Exception:
            return 0

    def _get_configured_and_active_stores(self) -> List[str]:
        """
        Discovers all active and configured stores dynamically from:
        1. Configured category URLs (config.yaml)
        2. Configured direct product URLs (config.yaml)
        3. Custom targets added via Telegram /ekle (Database)
        4. Products currently stored in Database
        """
        stores = set()
        for cat in getattr(self, "categories", []):
            url = cat.get("url") if isinstance(cat, dict) else str(cat)
            if url:
                stores.add(self.get_store_label(url))

        for prod in getattr(self, "products", []):
            url = prod.get("url") if isinstance(prod, dict) else str(prod)
            if url:
                stores.add(self.get_store_label(url))

        try:
            custom_targets = self.db.get_custom_targets()
            for ct in custom_targets:
                if ct.get("url"):
                    stores.add(self.get_store_label(ct["url"]))
        except Exception:
            pass

        try:
            if hasattr(self.db, "get_all_stores"):
                for s in self.db.get_all_stores():
                    stores.add(s)
            else:
                for p in self.db.get_all_products():
                    s = p.get("store")
                    if s:
                        stores.add(s)
        except Exception:
            pass

        clean_stores = set()
        for s in stores:
            if not s:
                continue
            if s == "Vatan Bilgisayar":
                clean_stores.add("Vatan")
            else:
                clean_stores.add(s)

        if not clean_stores:
            clean_stores = {"Vatan", "MediaMarkt", "Amazon", "Teknosa", "İncehesap", "İtopya", "Hepsiburada"}

        return sorted(list(clean_stores))

    def get_scraper_for_url(self, url: str) -> Any:
        """Routes a URL to its specialized store scraper."""
        if self.custom_scraper:
            return self.custom_scraper
        url_lower = url.lower()
        if "teknosa.com" in url_lower:
            return self.teknosa_scraper
        if "mediamarkt.com" in url_lower:
            return self.mediamarkt_scraper
        if "amazon.com" in url_lower:
            return self.amazon_scraper
        if "incehesap.com" in url_lower:
            return self.incehesap_scraper
        if "itopya.com" in url_lower:
            return self.itopya_scraper
        if "gaming.gen.tr" in url_lower:
            return self.gaming_gen_scraper
        if "tebilon.com" in url_lower:
            return self.tebilon_scraper
        if "sinerji.gen.tr" in url_lower:
            return self.sinerji_scraper
        if "hepsiburada.com" in url_lower:
            return self.hepsiburada_scraper
        return self.vatan_scraper

    def _load_config(self, config_path: str) -> None:
        """Loads configuration from YAML file or falls back to safe defaults."""
        config_data: Dict[str, Any] = {}
        resolved_path = _resolve_file_path(config_path, "config.yaml")
        target_path = Path(resolved_path)

        if not target_path.exists():
            # If config.yaml is not found, check if config.example.yaml exists only for default paths
            if config_path in ("fiyat_alarm_botu/config.yaml", "config.yaml"):
                example_path = _resolve_file_path(None, "config.example.yaml")
                if os.path.exists(example_path):
                    target_path = Path(example_path)
                    logger.warning(
                        f"Yapılandırma dosyası ({config_path}) bulunamadı. "
                        f"Örnek şablon yüklendi: {example_path}"
                    )

        if target_path.exists():
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    loaded = yaml.safe_load(f)
                    if isinstance(loaded, dict):
                        config_data = loaded
                self.config_path = str(target_path)
            except Exception as e:
                logger.error(f"Yapılandırma dosyası okunurken hata oluştu ({target_path}): {e}")
        else:
            logger.warning(f"Yapılandırma dosyası bulunamadı ({config_path}). Varsayılan ayarlar kullanılacak.")

        # Telegram settings
        tg_cfg = config_data.get("telegram") or {}
        self.telegram_bot_token = str(tg_cfg.get("bot_token") or "")
        self.telegram_chat_id = str(tg_cfg.get("chat_id") or "")

        # Discord settings
        discord_cfg = config_data.get("discord") or {}
        self.discord_webhook_url = str(discord_cfg.get("webhook_url") or "")
        self.discord_enabled = bool(discord_cfg.get("enabled", False))

        # Web dashboard settings
        dash_cfg = config_data.get("web_dashboard") or {}
        self.dashboard_enabled = bool(dash_cfg.get("enabled", False))
        self.dashboard_host = str(dash_cfg.get("host") or "127.0.0.1")
        self.dashboard_port = int(dash_cfg.get("port") or 8080)

        # General engine settings
        settings = config_data.get("settings") or {}
        self.interval_seconds = int(settings.get("interval_seconds", 300))
        self.interval_jitter_range = int(settings.get("interval_jitter_range", 0))
        self.min_discount_tl = float(settings.get("min_discount_tl", 100.0))
        self.min_discount_percent = float(settings.get("min_discount_percent", 1.0))
        self.request_timeout = int(settings.get("request_timeout_seconds", 15))
        self.jitter_min = float(settings.get("jitter_min_seconds", 1.2))
        self.jitter_max = float(settings.get("jitter_max_seconds", 2.2))
        self.notify_on_new_product = bool(settings.get("notify_on_new_product", False))
        self.notify_on_catalog_update = bool(settings.get("notify_on_catalog_update", False))
        self.notify_on_restock_categories = bool(settings.get("notify_on_restock_categories", False))
        self.discovery_cycle_interval = int(settings.get("discovery_cycle_interval", 4))

        # Target Alerts (Sniping / Avcı Kuralları)
        self.target_alerts = config_data.get("target_alerts") or []
        self._alerted_targets = set()
        self._cycle_seen_prices: Dict[str, float] = {}
        self._stale_card_cache: Dict[str, float] = {}

        # VIP Priority Keywords (Ryzen 7800X3D, 9800X3D, etc. - instant alert on any price drop)
        raw_priority = config_data.get("priority_keywords")
        if raw_priority and isinstance(raw_priority, list):
            self.priority_keywords = [str(k).strip().lower() for k in raw_priority if str(k).strip()]
        else:
            self.priority_keywords = []

        # Tracked targets
        self.categories = config_data.get("categories") or []
        self.products = config_data.get("products") or []

    def is_priority_product(self, title: str, url: str) -> bool:
        """
        Determines whether a product is a VIP priority target.
        Matches configured priority keywords (e.g. 7800x3d, 9800x3d)
        or products explicitly configured with priority: true or vip: true.
        """
        text = f"{title} {url}".lower()
        for kw in self.priority_keywords:
            if kw and kw in text:
                # If keyword is CPU (7800x3d, 9800x3d), enforce pure CPU guard so prebuilts/coolers are excluded
                if any(c in kw for c in ["7800x3d", "9800x3d"]):
                    if not is_pure_cpu(title, kw):
                        continue
                return True

        # Check if explicitly configured as priority/vip in products config
        url_clean = url.split("?")[0].rstrip("/")
        for p in self.products:
            if isinstance(p, dict) and (p.get("priority") or p.get("vip")):
                p_url = str(p.get("url", "")).split("?")[0].rstrip("/")
                if p_url and p_url in url_clean:
                    return True
        return False

    def is_qualified_discount(
        self,
        title: str,
        url: str,
        old_price: float,
        new_price: float,
    ) -> Tuple[bool, bool]:
        """
        Evaluates whether a detected price drop is qualified for notification.
        Returns a tuple: (is_qualified: bool, is_vip: bool).

        Rules:
        1. VIP Fast-Track (Ryzen 7800X3D, 9800X3D, explicit products):
           - Any real drop (saving >= 50 TL and drop >= 0.5%) triggers an instant VIP alert.
        2. Glitch / Deep Drop:
           - Drop >= 25% and saving >= 100 TL triggers immediately (abnormal deal or price error).
        3. High-Ticket Products (old_price >= 30,000 TL, e.g. Prebuilt PCs, RTX 5080/5090):
           - Eliminates low-percentage noise: requires discount_pct >= max(5.0, self.min_discount_percent)
             AND saving >= max(1500.0, self.min_discount_tl).
        4. Standard Catalog Products (old_price < 30,000 TL):
           - Requires BOTH minimum percentage (>= self.min_discount_percent)
             AND minimum nominal savings (>= min(self.min_discount_tl, 250.0)).
        """
        if old_price <= 0 or new_price <= 0 or new_price >= old_price:
            return (False, False)

        saving_tl = old_price - new_price
        discount_pct = (saving_tl / old_price * 100.0)

        # 0. Explicit min_drop_tl override from products config (e.g. 1 TL bile indirim uyarısı)
        url_clean = url.split("?")[0].rstrip("/")
        for p in self.products:
            if isinstance(p, dict) and "min_drop_tl" in p:
                p_url = str(p.get("url", "")).split("?")[0].rstrip("/")
                if p_url and p_url in url_clean:
                    if saving_tl >= float(p["min_drop_tl"]):
                        return (True, True)
                    return (False, True)

        is_vip = self.is_priority_product(title, url)

        # 1. VIP Fast-Track
        if is_vip:
            # Standalone pure CPUs (7800X3D, 9800X3D) notify on ANY drop >= 1 TL
            if any(c in title.lower() for c in ["7800x3d", "9800x3d"]) and is_pure_cpu(title):
                if saving_tl >= 1.0:
                    return (True, True)
                return (False, True)

            if saving_tl >= 50.0 and discount_pct >= 0.5:
                return (True, True)
            return (False, True)

        # 2. Glitch / Deep Discount
        if discount_pct >= 25.0 and saving_tl >= 100.0:
            return (True, False)

        # 3. High-Ticket Items (>= 30,000 TL)
        if old_price >= 30000.0:
            required_pct = max(5.0, self.min_discount_percent)
            required_tl = max(1500.0, self.min_discount_tl)
            if discount_pct >= required_pct and saving_tl >= required_tl:
                return (True, False)
            return (False, False)

        # 4. Standard Catalog Items (< 30,000 TL)
        required_pct = self.min_discount_percent
        required_tl = min(self.min_discount_tl, 250.0)
        if discount_pct >= required_pct and saving_tl >= required_tl:
            return (True, False)

        return (False, False)

    def _apply_jitter(self) -> None:
        """Applies a small randomized jitter pause between HTTP requests to prevent rate-limiting."""
        if self.jitter_max > 0:
            delay = random.uniform(self.jitter_min, self.jitter_max)
            time.sleep(delay)

    async def _apply_jitter_async(self) -> None:
        """Applies a non-blocking randomized micro-jitter pause between HTTP requests."""
        if self.jitter_max > 0:
            # Ultra-light micro-jitter (0.05s - 0.12s) prevents request bunching while maximizing throughput
            delay = random.uniform(min(0.05, self.jitter_min), min(0.12, self.jitter_max))
            await asyncio.sleep(delay)

    def get_next_interval(self) -> int:
        """Calculates randomized delay for the next cycle to mimic natural human behavior."""
        jitter_range = getattr(self, "interval_jitter_range", 0)
        if jitter_range > 0:
            low = max(30, self.interval_seconds - jitter_range)
            high = self.interval_seconds + jitter_range
            return random.randint(low, high)
        return self.interval_seconds

    def _process_product(
        self,
        parsed: ParsedProduct,
        category: str,
        stats: Dict[str, int],
        notify_restock: bool = False,
        is_detail_page: bool = False,
    ) -> None:
        """
        Evaluates a single parsed product against database history,
        detects price drops, new product additions, and restocks,
        and triggers notifications according to threshold rules.
        """
        # Fetch previous record before upsert
        old_prod = None
        if hasattr(self, "_product_cache") and self._product_cache:
            old_prod = self._product_cache.get(parsed.url)
        if old_prod is None:
            old_prod = self.db.get_product_by_url(parsed.url)
        old_price = float(old_prod["current_price"]) if old_prod else None
        old_lowest = float(old_prod["lowest_price"]) if old_prod else None
        old_stock = bool(old_prod["is_in_stock"]) if old_prod else None

        prod_category = category or (old_prod.get("category", "") if old_prod else "")
        url_lower = parsed.url.lower()

        # Prevent flip-flopping across overlapping categories or carousel cards within the same cycle
        # Prevent false-positive accessories from polluting primary hardware categories
        if prod_category and is_accessory_for_category(parsed.title, prod_category):
            logger.debug(f"[Aksesuar Filtrelendi] '{parsed.title}' {prod_category} kategorisine uymadığı için atlandı.")
            return

        # Strict single-flight cycle deduplication
        if parsed.url in self._cycle_seen_prices:
            return

        self._cycle_seen_prices[parsed.url] = parsed.effective_price

        store_name = self.get_store_label(parsed.url)

        # Live Product Detail Verification Gate (Anti-Phantom / Anti-Stale Gate)
        # If an existing product is encountered on a category card with a candidate price drop,
        # DO NOT mutate the database or record price_history until we verify against the live detail page!
        if (
            not self.is_baseline_run
            and not is_detail_page
            and old_prod is not None
            and old_price is not None
            and old_price > 0
            and parsed.effective_price > 0
            and parsed.effective_price < old_price
        ):
            # 1. Skip if this exact card price was already checked and confirmed stale/phantom
            if hasattr(self, "_stale_card_cache") and self._stale_card_cache.get(parsed.url) == parsed.effective_price:
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            # 2. Verify with live product detail page
            verified_prod = None
            try:
                active_scraper = self.get_scraper_for_url(parsed.url)
                if hasattr(active_scraper, "parse_product_page"):
                    detail_html = active_scraper.fetch_html(parsed.url)
                    if detail_html:
                        verified_prod = active_scraper.parse_product_page(detail_html, url=parsed.url)
            except Exception as e:
                logger.debug(
                    f"[DOĞRULANAMADI / BİLDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Canlı ürün sayfası doğrulanamadı ({e}). Hatalı alarmı önlemek için bildirim iptal edildi."
                )
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            if not verified_prod:
                logger.debug(
                    f"[DOĞRULANAMADI / BİLDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Canlı ürün detay sayfası doğrulanamadı. Hatalı alarmı önlemek için bildirim iptal edildi."
                )
                self.db.update_last_checked(parsed.url)
                stats["scanned_products"] += 1
                return

            # Check A: Live page is out of stock
            if not verified_prod.is_in_stock:
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                logger.debug(
                    f"[STOKTA YOK / İNDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Kategori kartı indirim dedi ancak canlı ürün sayfası stokta yok. Bildirim iptal edildi."
                )
                self.db.upsert_product(
                    url=parsed.url,
                    title=verified_prod.title or parsed.title,
                    store=store_name,
                    normal_price=verified_prod.normal_price,
                    campaign_price=verified_prod.campaign_price,
                    campaign_name=verified_prod.campaign_name,
                    is_in_stock=False,
                    category=prod_category,
                    seller=getattr(verified_prod, "seller", getattr(parsed, "seller", None)),
                )
                stats["scanned_products"] += 1
                return

            # Check B: Live page price is higher than category card price (Phantom/Stale card price)
            if verified_prod.effective_price > parsed.effective_price:
                if hasattr(self, "_stale_card_cache"):
                    self._stale_card_cache[parsed.url] = parsed.effective_price
                logger.debug(
                    f"[SAHTE/GECİKMİŞ İNDİRİM İPTAL EDİLDİ] {parsed.title}: "
                    f"Kategori kartı {parsed.effective_price:,.2f} TL dedi ancak canlı ürün sayfası "
                    f"{verified_prod.effective_price:,.2f} TL. Bildirim iptal edildi."
                )
                self.db.upsert_product(
                    url=parsed.url,
                    title=verified_prod.title or parsed.title,
                    store=store_name,
                    normal_price=verified_prod.normal_price,
                    campaign_price=verified_prod.campaign_price,
                    campaign_name=verified_prod.campaign_name,
                    is_in_stock=verified_prod.is_in_stock,
                    category=prod_category,
                    seller=getattr(verified_prod, "seller", getattr(parsed, "seller", None)),
                )
                stats["scanned_products"] += 1
                return

            # Check C: Verified price confirms the drop!
            if not verified_prod.campaign_name and parsed.campaign_name:
                verified_prod.campaign_name = parsed.campaign_name
                if not verified_prod.campaign_price and parsed.campaign_price:
                    verified_prod.campaign_price = parsed.campaign_price
            parsed = verified_prod

        updated_row, is_new, is_price_drop = self.db.upsert_product(
            url=parsed.url,
            title=parsed.title,
            store=store_name,
            normal_price=parsed.normal_price,
            campaign_price=parsed.campaign_price,
            campaign_name=parsed.campaign_name,
            is_in_stock=parsed.is_in_stock,
            category=prod_category,
            seller=getattr(parsed, "seller", None),
            coupon_discount=getattr(parsed, "coupon_discount", None),
            coupon_description=getattr(parsed, "coupon_description", None),
        )
        if hasattr(self, "_product_cache") and self._product_cache is not None:
            self._product_cache[parsed.url] = updated_row
        stats["scanned_products"] += 1

        # 0. Check User-Defined Target / Sniping Alerts
        if self.target_alerts and parsed.effective_price > 0 and parsed.is_in_stock:
            title_lower = parsed.title.lower()
            for rule in self.target_alerts:
                kw = str(rule.get("keyword", "")).strip().lower()
                max_price = float(rule.get("max_price", 0.0))
                min_price = float(rule.get("min_price", 0.0))

                # Check price bounds
                if min_price > 0 and parsed.effective_price < min_price:
                    continue
                if max_price > 0 and parsed.effective_price > max_price:
                    continue

                # Guard GPU sniping alerts against cables, brackets, and accessories
                if any(g in kw for g in ["5090", "5080", "5070", "5060"]) and is_accessory_for_category(parsed.title, "Ekran Kartı"):
                    continue

                # Guard CPU sniping alerts (7800x3d, 9800x3d) strictly against prebuilt PCs, liquid coolers, and cases
                if any(c in kw for c in ["7800x3d", "9800x3d"]) and not is_pure_cpu(parsed.title, kw):
                    continue

                if kw and kw in title_lower:
                    target_key = (parsed.url, kw)
                    if target_key not in self._alerted_targets:
                        self._alerted_targets.add(target_key)
                        self.notifier.send_target_hit(updated_row, rule)
                        if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                            try:
                                self.discord_notifier.send_target_alert(updated_row, target_price=float(rule.get("max_price", 0)))
                            except Exception:
                                pass

        if is_new:
            stats["new_products"] += 1
            if self.is_baseline_run:
                logger.debug(f"[Taban Fiyat] {parsed.title} ({parsed.effective_price} TL)")
            else:
                # Check for Peer Price Glitch (Emsal Fiyat Hatası)
                # If a newly listed item is >= 35% cheaper than the cheapest peer in DB
                peer = self.db.find_peer_benchmark(parsed.title, exclude_url=parsed.url)
                if (
                    peer
                    and peer["min_price"] > 0
                    and parsed.effective_price > 0
                    and parsed.is_in_stock
                    and parsed.effective_price <= 0.65 * peer["min_price"]
                ):
                    old_peer_price = peer["min_price"]
                    saving_tl = old_peer_price - parsed.effective_price
                    discount_pct = (saving_tl / old_peer_price * 100.0)
                    logger.info(
                        f"[EMSAL FİYAT HATASI] {parsed.title}: Emsal {old_peer_price:,.2f} TL -> Yeni {parsed.effective_price:,.2f} TL "
                        f"(-{saving_tl:,.2f} TL | %{discount_pct:.1f})"
                    )
                    self.ui.log_price_drop(
                        title=f"[FİYAT HATASI / YENİ] {parsed.title}",
                        store=store_name,
                        old_price=old_peer_price,
                        new_price=parsed.effective_price,
                        saving=saving_tl,
                        pct=discount_pct,
                        url=parsed.url,
                    )
                    self.notifier.send_price_drop(
                        updated_row,
                        old_price=old_peer_price,
                        new_price=parsed.effective_price,
                        is_lowest=True,
                    )
                    stats["price_drops"] += 1
                else:
                    logger.info(f"[Yeni Ürün Taban Kaydı] {parsed.title} ({parsed.effective_price} TL)")
                    if self.notify_on_new_product:
                        self.notifier.send_new_product(updated_row)
        else:
            # 1. Restock alert (went from out-of-stock to in-stock)
            new_stock = bool(updated_row["is_in_stock"])
            if (old_stock is False) and new_stock:
                self.ui.log_restock(
                    title=parsed.title,
                    store=updated_row.get("store", "Bilinmiyor"),
                    price=parsed.effective_price,
                    url=parsed.url,
                )
                if notify_restock:
                    self.notifier.send_restock(updated_row)
                    if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                        try:
                            self.discord_notifier.send_restock(updated_row)
                        except Exception:
                            pass
                    stats["restocks"] += 1
                else:
                    logger.debug(f"[Stok Bildirimi Atlandı] {parsed.title} için notify_restock kapalı.")

            # 2. Price drop alert (price decreased to a valid positive price)
            if is_price_drop and old_price is not None and old_price > 0:
                if updated_row.get("is_muted"):
                    logger.debug(f"[Sessize Alındı / Muted] {parsed.title}: Bildirim atlandı.")
                    return
                new_price = float(updated_row["current_price"])
                if new_price > 0:
                    saving_tl = old_price - new_price
                    discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0

                    is_qualified, is_vip = self.is_qualified_discount(
                        title=parsed.title,
                        url=parsed.url,
                        old_price=old_price,
                        new_price=new_price,
                    )

                    if is_qualified:
                        is_lowest = (old_lowest is None or old_lowest <= 0) or (new_price <= old_lowest)
                        self.ui.log_price_drop(
                            title=parsed.title,
                            store=updated_row.get("store", "Bilinmiyor"),
                            old_price=old_price,
                            new_price=new_price,
                            saving=saving_tl,
                            pct=discount_pct,
                            url=parsed.url,
                        )
                        try:
                            if __package__:
                                from .analytics import analyze_discount
                            else:
                                from analytics import analyze_discount
                            fake_analysis = analyze_discount(
                                db=self.db,
                                product_id=updated_row["id"],
                                new_price=new_price,
                                claimed_old_price=old_price,
                            )
                        except Exception:
                            fake_analysis = None

                        is_glitch = bool(discount_pct >= 50.0 and saving_tl >= 2500.0)
                        is_all_time_low = bool(old_lowest is not None and old_lowest > 0 and new_price < (old_lowest - 1.0))
                        try:
                            cross_store_matches = self.db.find_cross_store_prices(
                                title=parsed.title,
                                current_store=updated_row.get("store", ""),
                                category=updated_row.get("category", ""),
                                limit=3,
                            )
                        except Exception:
                            cross_store_matches = []

                        self.notifier.send_price_drop(
                            updated_row,
                            old_price=old_price,
                            new_price=new_price,
                            is_lowest=is_lowest,
                            fake_analysis=fake_analysis,
                            is_vip=is_vip,
                            is_glitch=is_glitch,
                            is_all_time_low=is_all_time_low,
                            cross_store_matches=cross_store_matches,
                        )
                        if hasattr(self, "discord_notifier") and self.discord_notifier.is_configured():
                            try:
                                self.discord_notifier.send_price_drop(
                                    updated_row,
                                    old_price=old_price,
                                    new_price=new_price,
                                    is_lowest=is_lowest,
                                    is_glitch=is_glitch,
                                    is_all_time_low=is_all_time_low,
                                    cross_store_matches=cross_store_matches,
                                    is_vip=is_vip,
                                )
                            except Exception as e:
                                logger.debug(f"Discord fiyat bildirimi hatası: {e}")
                        stats["price_drops"] += 1
                    else:
                        vip_tag = " [VIP]" if is_vip else ""
                        logger.debug(
                            f"[Filtrelendi / Eşik Altı]{vip_tag} {parsed.title}: -{saving_tl:.2f} TL (%{discount_pct:.1f})"
                        )

    @staticmethod
    def interleave_targets(targets: List[Any]) -> List[Any]:
        """
        Groups targets by domain and round-robin interleaves them.
        Prevents hitting the same store domain repeatedly in rapid bursts.
        """
        from collections import defaultdict, deque
        from urllib.parse import urlparse

        grouped = defaultdict(deque)
        for t in targets:
            url = t.get("url", "") if isinstance(t, dict) else str(t)
            domain = urlparse(url).netloc.lower() or "other"
            grouped[domain].append(t)

        interleaved = []
        while grouped:
            for domain in list(grouped.keys()):
                interleaved.append(grouped[domain].popleft())
                if not grouped[domain]:
                    del grouped[domain]
        return interleaved

    @staticmethod
    def get_store_label(url: str) -> str:
        """Returns clean display name for a retailer store URL."""
        u = url.lower()
        if "mediamarkt" in u:
            return "MediaMarkt"
        if "amazon" in u:
            return "Amazon"
        if "teknosa" in u:
            return "Teknosa"
        if "incehesap" in u:
            return "İncehesap"
        if "itopya" in u:
            return "İtopya"
        if "gaming.gen.tr" in u:
            return "Gaming.gen.tr"
        if "tebilon" in u:
            return "Tebilon"
        if "sinerji" in u:
            return "Sinerji"
        if "hepsiburada" in u:
            return "Hepsiburada"
        return "Vatan"

    def is_target_due(self, item: Any) -> bool:
        """
        Checks whether a target (category or discovery query) is due to run in the current cycle.
        Direct product targets and regular categories run every cycle.
        Items marked with 'discovery: true' run periodically (e.g. every 4 cycles) to discover new products.
        """
        if not isinstance(item, dict):
            return True
        if item.get("discovery"):
            interval = int(item.get("cycle_interval") or self.discovery_cycle_interval)
            if interval <= 1 or self.is_baseline_run:
                return True
            current = max(1, getattr(self, "current_cycle", 1))
            return ((current - 1) % interval) == 0
        return True


    def inspect_priority_coupons(self, batch_size: int = 15) -> int:
        """
        Background Round-Robin Coupon Inspector.
        Inspects live product detail pages for prioritized categories:
        (İşlemci, Ekran Kartı, Oyuncu Monitörü, RAM Bellek, RAM)
        without blocking or stalling the main 75-second cycle.
        Safely discovers store coupons (e.g. 1.000 TL coupon on Hepsiburada/Amazon)
        and triggers price drop notifications if coupon reduces effective price.
        """
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, url, title, store, category, current_price, normal_price, campaign_price, is_in_stock, seller
                FROM products
                WHERE is_in_stock = 1
                  AND (
                    LOWER(category) IN ('işlemci', 'islemci', 'ekran kartı', 'ekran karti', 'oyuncu monitörü', 'oyuncu monitoru', 'ram bellek', 'ram')
                    OR LOWER(title) LIKE '%7800x3d%'
                    OR LOWER(title) LIKE '%9800x3d%'
                    OR LOWER(title) LIKE '%5090%'
                    OR LOWER(title) LIKE '%5080%'
                    OR LOWER(title) LIKE '%5070%'
                  )
                ORDER BY id ASC
            """)
            rows = cursor.fetchall()

        if not rows:
            return 0

        if not hasattr(self, "_coupon_cursor_idx"):
            self._coupon_cursor_idx = 0

        total = len(rows)
        batch = []
        for i in range(min(batch_size, total)):
            idx = (self._coupon_cursor_idx + i) % total
            batch.append(dict(rows[idx]))
        self._coupon_cursor_idx = (self._coupon_cursor_idx + len(batch)) % total

        updated_count = 0

        def _check_single_coupon_item(item: Dict[str, Any]) -> int:
            url = item["url"]
            try:
                scraper = self.get_scraper_for_url(url)
                if not hasattr(scraper, "parse_product_page"):
                    return 0
                html = scraper.fetch_html(url)
                if not html:
                    return 0
                parsed = scraper.parse_product_page(html, url=url)
                if not parsed:
                    return 0

                if any(kw in item["title"].lower() for kw in ["7800x3d", "9800x3d"]):
                    if not is_pure_cpu(parsed.title or item["title"]):
                        return 0

                if parsed.coupon_discount and parsed.coupon_discount > 0:
                    updated_row, is_new, is_price_drop = self.db.upsert_product(
                        url=url,
                        title=parsed.title or item["title"],
                        store=item["store"],
                        normal_price=parsed.normal_price,
                        campaign_price=parsed.campaign_price,
                        campaign_name=parsed.campaign_name,
                        is_in_stock=parsed.is_in_stock,
                        category=item["category"],
                        seller=getattr(parsed, "seller", item.get("seller")),
                        coupon_discount=parsed.coupon_discount,
                        coupon_description=parsed.coupon_description,
                    )
                    if is_price_drop:
                        logger.info(
                            f"🎟️ [KUPON YAKALANDI] {item['title']}: "
                            f"{parsed.coupon_discount:,.2f} TL kupon! Net Fiyat: {parsed.effective_price:,.2f} TL"
                        )
                        self.notifier.send_price_drop(
                            updated_row,
                            old_price=item["current_price"],
                            new_price=parsed.effective_price,
                        )
                    return 1
            except Exception as e:
                logger.debug(f"Kupon arka plan kontrol hatası ({url}): {e}")
            return 0

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(_check_single_coupon_item, batch))
            updated_count = sum(results)

        return updated_count

    def run_cycle(self) -> Dict[str, int]:
        """
        Executes a single end-to-end scanning cycle:
        - Scrapes configured category pages (interleaved by retailer to prevent rate-limiting).
        - Scrapes configured direct product pages (interleaved).
        - Upserts products and emits Telegram notifications.
        - Returns execution statistics dictionary.
        """
        cycle_start = time.time()
        stats: Dict[str, Any] = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
            "duration_seconds": 0.0,
        }

        self.current_cycle += 1
        was_baseline = self.is_baseline_run
        self._cycle_seen_prices.clear()

        # 1. Category Listing Pages (Interleaved across retailers; respects periodic discovery intervals)
        active_categories = [c for c in self.categories if self.is_target_due(c)]
        interleaved_categories = self.interleave_targets(active_categories)
        interleaved_products = self.interleave_targets(self.products)
        total_targets = len(interleaved_categories) + len(interleaved_products)
        current_target_idx = 0

        for cat_item in interleaved_categories:
            url = cat_item.get("url") if isinstance(cat_item, dict) else str(cat_item)
            category_name = cat_item.get("category", "") if isinstance(cat_item, dict) else ""
            if not url:
                continue

            current_target_idx += 1
            store_label = self.get_store_label(url)

            self.ui.update_progress(
                store=store_label,
                target_name=category_name or "Genel Kategori",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            try:
                active_scraper = self.get_scraper_for_url(url)
                html = active_scraper.fetch_html(url)
                products = active_scraper.parse_category_page(html)
                stats["scanned_categories"] += 1
                cat_notify_restock = bool(cat_item.get("notify_restock", self.notify_on_restock_categories)) if isinstance(cat_item, dict) else self.notify_on_restock_categories
                for prod in products:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=cat_notify_restock,
                    )
            except Exception as e:
                if any(k in str(e).lower() for k in ["bakım", "403", "503", "koruma", "cloudflare"]):
                    self.ui.log_warning(f"[{store_label}] Site geçici koruma/Cloudflare modunda olduğu için atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Kategori taranırken hata oluştu ({url}): {e}")
                stats["errors"] += 1
            finally:
                self._apply_jitter()

        # 2. Direct Product Detail Pages (Interleaved across stores)
        for prod_item in interleaved_products:
            url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
            category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
            notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
            if not url:
                continue

            current_target_idx += 1
            store_label = self.get_store_label(url)

            self.ui.update_progress(
                store=store_label,
                target_name=f"Özel: {category_name or 'Ürün'}",
                current=current_target_idx,
                total=total_targets,
                product_count=self._get_product_count(),
            )

            try:
                active_scraper = self.get_scraper_for_url(url)
                html = active_scraper.fetch_html(url)
                prod = active_scraper.parse_product_page(html, url=url)
                if prod:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                        is_detail_page=True,
                    )
            except Exception as e:
                if any(k in str(e).lower() for k in ["bakım", "403", "503", "koruma", "cloudflare", "captcha"]):
                    self.ui.log_warning(f"[{store_label}] Ürün sayfası geçici koruma/CAPTCHA modunda olduğu için atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Ürün sayfası taranırken hata oluştu ({url}): {e}")
                stats["errors"] += 1
            finally:
                self._apply_jitter()

        self.ui.clear_progress()

        # If this was a baseline seeding run, finalize and switch off baseline flag
        if was_baseline:
            logger.info(
                f"{stats['new_products']} ürün taban fiyat olarak kaydedildi. "
                "Sonraki döngülerde yeni ürün ve indirim bildirimleri aktif olacak."
            )
            self.is_baseline_run = False

        if not was_baseline and getattr(self, "notify_on_catalog_update", False) and stats.get("new_products", 0) > 0 and self.notifier.is_configured():
            try:
                cat_counts = self.db.get_category_counts() if hasattr(self.db, "get_category_counts") else None
                self.notifier.send_catalog_update(
                    new_count=stats["new_products"],
                    total_count=self._get_product_count(),
                    stores=self._get_configured_and_active_stores(),
                    category_breakdown=cat_counts,
                )
            except Exception as e:
                logger.debug(f"Katalog güncelleme bildirimi gönderilemedi: {e}")

        if not was_baseline:
            try:
                self.inspect_priority_coupons(batch_size=15)
            except Exception as e:
                logger.debug(f"Kupon arka plan kontrol hatası: {e}")

        elapsed = time.time() - cycle_start
        stats["duration_seconds"] = round(elapsed, 2)
        self.last_cycle_duration = elapsed
        self.ui.last_duration = elapsed

        # Write status file for non-CMD / background inspection
        try:
            with open("durum.txt", "w", encoding="utf-8") as f:
                f.write(
                    f"Son Tarama: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Tarama Süresi: {elapsed:.1f} saniye\n"
                    f"Durum: AKTİF (Çalışıyor)\n"
                    f"Kayıtlı Ürün: {self._get_product_count()}\n"
                    f"Son İndirim Sayısı: {stats['price_drops']}\n"
                    f"Son Hata Sayısı: {stats['errors']}\n"
                )
        except Exception:
            pass

        return stats

    async def run_cycle_async(self, max_concurrency_per_domain: int = 2) -> Dict[str, int]:
        """
        Executes a single end-to-end scanning cycle asynchronously (v2 Turbo Engine):
        - Scrapes configured category and direct product pages concurrently across stores.
        - Limits concurrency per retail domain using asyncio.Semaphore to avoid rate-limiting.
        - Safely serializes database updates using asyncio.Lock.
        - Isolates errors so a single retail failure does not abort other store scans.
        - Returns execution statistics dictionary.
        """
        cycle_start = time.time()
        stats: Dict[str, Any] = {
            "scanned_categories": 0,
            "scanned_products": 0,
            "price_drops": 0,
            "new_products": 0,
            "restocks": 0,
            "errors": 0,
            "duration_seconds": 0.0,
        }

        was_baseline = self.is_baseline_run
        self._cycle_seen_prices.clear()

        # High-performance in-memory product cache for O(1) lookups
        try:
            all_prods = self.db.get_all_products()
            self._product_cache = {p["url"]: dict(p) for p in all_prods}
        except Exception:
            self._product_cache = {}
        cached_product_count = len(self._product_cache)

        from concurrent.futures import ThreadPoolExecutor
        executor = ThreadPoolExecutor(max_workers=64, thread_name_prefix="ScraperWorker")
        loop = asyncio.get_running_loop()

        domain_semaphores: Dict[str, asyncio.Semaphore] = {}

        def _get_domain(u: str) -> str:
            try:
                return urlparse(u).netloc.lower() or "other"
            except Exception:
                return "other"

        def _get_domain_limit(d: str) -> int:
            if "hepsiburada" in d:
                return 6
            if "amazon" in d:
                return 3
            if "incehesap" in d:
                return 8
            if "vatan" in d:
                return 5
            if "mediamarkt" in d:
                return 6
            if "itopya" in d:
                return 5
            if "gaming.gen.tr" in d:
                return 5
            if "tebilon" in d:
                return 5
            if "sinerji" in d:
                return 5
            return max(5, max_concurrency_per_domain)

        self.current_cycle += 1
        active_categories = [c for c in self.categories if self.is_target_due(c)]
        interleaved_categories = self.interleave_targets(active_categories)
        interleaved_products = self.interleave_targets(self.products)
        total_targets = len(interleaved_categories) + len(interleaved_products)
        completed_targets = 0

        async def _scrape_category(cat_item: Any) -> None:
            nonlocal completed_targets, cached_product_count
            url = cat_item.get("url") if isinstance(cat_item, dict) else str(cat_item)
            category_name = cat_item.get("category", "") if isinstance(cat_item, dict) else ""
            if not url:
                return

            domain = _get_domain(url)
            sem = domain_semaphores.setdefault(domain, asyncio.Semaphore(_get_domain_limit(domain)))
            store_label = self.get_store_label(url)

            try:
                active_scraper = self.get_scraper_for_url(url)
                async with sem:
                    html = await loop.run_in_executor(executor, active_scraper.fetch_html, url)

                products = await loop.run_in_executor(executor, active_scraper.parse_category_page, html)

                cat_notify_restock = bool(cat_item.get("notify_restock", self.notify_on_restock_categories)) if isinstance(cat_item, dict) else self.notify_on_restock_categories
                stats["scanned_categories"] += 1
                for prod in products:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=cat_notify_restock,
                    )
            except Exception as e:
                stats["errors"] += 1
                err_str = str(e).lower()
                if any(k in err_str for k in ["bakım", "403", "503", "koruma", "cloudflare"]):
                    self.ui.log_warning(f"[{store_label}] Site geçici koruma/Cloudflare modunda olduğu için atlandı: {category_name or url}")
                elif any(k in err_str for k in ["nameresolutionerror", "getaddrinfo", "11002", "failed to resolve", "could not resolve host"]):
                    self.ui.log_warning(f"[{store_label}] Geçici DNS/bağlantı yoğunluğu nedeniyle atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Kategori taranırken hata oluştu ({url}): {e}")
            finally:
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=category_name or "Genel Kategori",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )

        async def _scrape_product(prod_item: Any) -> None:
            nonlocal completed_targets, cached_product_count
            url = prod_item.get("url") if isinstance(prod_item, dict) else str(prod_item)
            category_name = prod_item.get("category", "") if isinstance(prod_item, dict) else ""
            notify_restock = bool(prod_item.get("notify_restock", False)) if isinstance(prod_item, dict) else False
            if not url:
                return

            url_lower = url.lower()
            if any(p in url_lower for p in ["/s?", "sayfa=", "?filtreler=", "-fiyatlari/"]) or url_lower.endswith("/s"):
                logger.warning(f"Kategori/Arama linki 'products' altında tespit edildi ve atlandı: {url}")
                return

            domain = _get_domain(url)
            sem = domain_semaphores.setdefault(domain, asyncio.Semaphore(_get_domain_limit(domain)))
            store_label = self.get_store_label(url)

            try:
                active_scraper = self.get_scraper_for_url(url)
                async with sem:
                    html = await loop.run_in_executor(executor, active_scraper.fetch_html, url)

                def _parse_prod():
                    return active_scraper.parse_product_page(html, url=url) if html else None

                prod = await loop.run_in_executor(executor, _parse_prod)

                if prod:
                    self._process_product(
                        prod,
                        category=category_name,
                        stats=stats,
                        notify_restock=notify_restock,
                        is_detail_page=True,
                    )
            except Exception as e:
                stats["errors"] += 1
                err_str = str(e).lower()
                if any(k in err_str for k in ["bakım", "403", "503", "koruma", "cloudflare"]):
                    self.ui.log_warning(f"[{store_label}] Ürün sayfası geçici koruma/503 modunda olduğu için atlandı: {category_name or url}")
                elif any(k in err_str for k in ["nameresolutionerror", "getaddrinfo", "11002", "failed to resolve", "could not resolve host"]):
                    self.ui.log_warning(f"[{store_label}] Geçici DNS/bağlantı yoğunluğu nedeniyle atlandı: {category_name or url}")
                else:
                    self.ui.log_error(f"[{store_label}] Ürün sayfası taranırken hata oluştu ({url}): {e}")
            finally:
                completed_targets += 1
                self.ui.update_progress(
                    store=store_label,
                    target_name=f"Özel: {category_name or 'Ürün'}",
                    current=completed_targets,
                    total=total_targets,
                    product_count=cached_product_count + stats.get("new_products", 0),
                )

        tasks = [
            asyncio.create_task(_scrape_category(c))
            for c in interleaved_categories
        ] + [
            asyncio.create_task(_scrape_product(p))
            for p in interleaved_products
        ]

        try:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            executor.shutdown(wait=False)

        self.ui.clear_progress()

        if was_baseline:
            logger.info(
                f"{stats['new_products']} ürün taban fiyat olarak kaydedildi. "
                "Sonraki döngülerde yeni ürün ve indirim bildirimleri aktif olacak."
            )
            self.is_baseline_run = False

        if not was_baseline and getattr(self, "notify_on_catalog_update", False) and stats.get("new_products", 0) > 0 and self.notifier.is_configured():
            try:
                cat_counts = self.db.get_category_counts() if hasattr(self.db, "get_category_counts") else None
                self.notifier.send_catalog_update(
                    new_count=stats["new_products"],
                    total_count=self._get_product_count(),
                    stores=self._get_configured_and_active_stores(),
                    category_breakdown=cat_counts,
                )
            except Exception as e:
                logger.debug(f"Katalog güncelleme bildirimi gönderilemedi: {e}")

        elapsed = time.time() - cycle_start
        stats["duration_seconds"] = round(elapsed, 2)
        self.last_cycle_duration = elapsed
        self.ui.last_duration = elapsed

        if not was_baseline:
            try:
                asyncio.create_task(asyncio.to_thread(self.inspect_priority_coupons, 15))
            except Exception as e:
                logger.debug(f"Kupon arka plan kontrol hatası: {e}")

        try:
            with open("durum.txt", "w", encoding="utf-8") as f:
                f.write(
                    f"Son Tarama: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Tarama Süresi: {elapsed:.1f} saniye\n"
                    f"Durum: AKTİF (Çalışıyor - v2 Async Turbo)\n"
                    f"Kayıtlı Ürün: {self._get_product_count()}\n"
                    f"Son İndirim Sayısı: {stats['price_drops']}\n"
                    f"Son Hata Sayısı: {stats['errors']}\n"
                )
        except Exception:
            pass

        return stats

    async def _run_forever_async(self, max_cycles: Optional[int] = None) -> None:
        """Runs async polling loop alongside real-time Telegram listener."""
        stop_event = asyncio.Event()
        tg_task = None
        if self.notifier.is_configured():
            tg_task = asyncio.create_task(self.telegram_bot.run_listener_async(stop_event))

        cycle_count = 0
        try:
            while max_cycles is None or cycle_count < max_cycles:
                changed_file = self.check_for_code_changes()
                if changed_file:
                    self.ui.clear_progress()
                    self.ui.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)

                cycle_count += 1
                self.current_cycle = cycle_count
                try:
                    self._load_config(self.config_path)
                except Exception as e:
                    logger.warning(f"Yapılandırma dosyası yeniden yüklenirken hata: {e}")
                start_time = time.time()
                self.ui.log_banner(
                    f"Tarama Döngüsü #{cycle_count} Başlatıldı "
                    f"({len(self.categories)} Kategori / {len(self.products)} Özel Ürün)"
                )
                try:
                    stats = await self.run_cycle_async()
                    elapsed = time.time() - start_time
                    self.ui.log_cycle_summary(
                        cycle_num=cycle_count,
                        elapsed=elapsed,
                        products=stats['scanned_products'],
                        drops=stats['price_drops'],
                        errors=stats['errors'],
                    )
                except Exception as e:
                    logger.error(f"Döngü #{cycle_count} sırasında hata oluştu: {e}", exc_info=True)

                if max_cycles is not None and cycle_count >= max_cycles:
                    break

                sleep_duration = self.get_next_interval()
                for remaining in range(sleep_duration, 0, -1):
                    if stop_event.is_set():
                        break
                    changed_file = self.check_for_code_changes()
                    if changed_file:
                        self.ui.clear_progress()
                        self.ui.log_banner(
                            f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                        )
                        sys.exit(42)
                    self.ui.countdown_tick(remaining)
                    await asyncio.sleep(1)
                self.ui.clear_progress()
        finally:
            stop_event.set()
            if tg_task:
                tg_task.cancel()
                try:
                    await tg_task
                except (asyncio.CancelledError, Exception):
                    pass

    def run_forever(self, max_cycles: Optional[int] = None, use_async: bool = False) -> None:
        """
        Runs continuous polling loop with interval_seconds sleep between cycles.
        Defaults to high-speed async execution (v2 Async Turbo Engine).
        Gracefully handles exceptions and KeyboardInterrupt.
        """
        mode_label = "v2 AsyncIO Turbo" if use_async else "v1 Sıralı"
        self.ui.log_banner(
            f"Fiyat Alarm Botu döngüsü başlatıldı. Tarama aralığı: {self.interval_seconds} saniye. Motor: {mode_label}"
        )

        if self.notifier.is_configured():
            try:
                active_stores = self._get_configured_and_active_stores()
                self.notifier.send_startup_alert(
                    product_count=self._get_product_count(),
                    interval_seconds=self.interval_seconds,
                    stores=active_stores,
                )
            except Exception as e:
                logger.debug(f"Startup bildirimi gönderilemedi: {e}")

        if use_async:
            try:
                asyncio.run(self._run_forever_async(max_cycles=max_cycles))
            except KeyboardInterrupt:
                self.ui.clear_progress()
                logger.info("Kullanıcı tarafından durduruldu (Ctrl+C). Fiyat Alarm Botu kapatılıyor.")
            return

        cycle_count = 0

        try:
            while max_cycles is None or cycle_count < max_cycles:
                changed_file = self.check_for_code_changes()
                if changed_file:
                    self.ui.clear_progress()
                    self.ui.log_banner(
                        f"🔄 [HOT-RELOAD] '{changed_file}' güncellendi! Bot otomatik yeniden başlatılıyor..."
                    )
                    sys.exit(42)

                cycle_count += 1
                try:
                    self._load_config(self.config_path)
                except Exception as e:
                    logger.warning(f"Yapılandırma dosyası yeniden yüklenirken hata: {e}")
                start_time = time.time()
                self.ui.log_banner(
                    f"Tarama Döngüsü #{cycle_count} Başlatıldı "
                    f"({len(self.categories)} Kategori / {len(self.products)} Özel Ürün)"
                )

                try:
                    stats = self.run_cycle()
                    elapsed = time.time() - start_time
                    self.ui.log_cycle_summary(
                        cycle_num=cycle_count,
                        elapsed=elapsed,
                        products=stats['scanned_products'],
                        drops=stats['price_drops'],
                        errors=stats['errors'],
                    )
                except Exception as e:
                    logger.error(f"Döngü #{cycle_count} sırasında hata oluştu: {e}", exc_info=True)

                if max_cycles is not None and cycle_count >= max_cycles:
                    break

                sleep_duration = self.get_next_interval()
                self.ui.countdown(sleep_duration, check_reload_fn=self.check_for_code_changes)

        except KeyboardInterrupt:
            self.ui.clear_progress()
            logger.info("Kullanıcı tarafından durduruldu (Ctrl+C). Fiyat Alarm Botu kapatılıyor.")


class TerminalProgressHandler(logging.StreamHandler):
    """
    Stream handler that automatically wipes in-place carriage-return progress text
    before emitting log records, preventing progress bar and log text from colliding.
    """
    def emit(self, record: logging.LogRecord) -> None:
        try:
            if hasattr(self.stream, "isatty") and self.stream.isatty():
                self.stream.write("\r" + " " * 95 + "\r")
                self.stream.flush()
        except Exception:
            pass
        super().emit(record)


def setup_colored_logging(level: int = logging.INFO) -> None:
    """Configures high-visibility colored console logging with UTF-8 support."""
    # Ensure UTF-8 console output for Windows cmd
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    try:
        import colorama
        colorama.init(autoreset=True)
    except Exception:
        if os.name == "nt":
            os.system("")

    handler = TerminalProgressHandler(sys.stdout)
    handler.setFormatter(ColoredConsoleFormatter())

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    try:
        file_handler = logging.FileHandler("bot.log", encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )
        root_logger.addHandler(file_handler)
    except Exception:
        pass


def parse_args(args: Optional[List[str]] = None) -> argparse.Namespace:
    """Parses command-line arguments for the bot engine."""
    parser = argparse.ArgumentParser(
        description="Fiyat Alarm Botu - Vatan Bilgisayar Fiyat & Stok Takip Motoru"
    )
    parser.add_argument(
        "--single-run",
        action="store_true",
        help="Tek bir tarama döngüsü çalıştırır ve çıkar (cron job veya test için).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="fiyat_alarm_botu/config.yaml",
        help="Yapılandırma dosyası yolu (varsayılan: fiyat_alarm_botu/config.yaml).",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=None,
        help="SQLite veritabanı dosyası yolu (varsayılan: price_tracker.db).",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="v1 sıralı tarama modunu kullanır (varsayılan: v2 AsyncIO Turbo).",
    )
    return parser.parse_args(args)


def disable_windows_quick_edit() -> None:
    """Disables QuickEdit Mode in Windows CMD to prevent accidental mouse clicks from freezing execution."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        h_stdin = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(h_stdin, ctypes.byref(mode)):
            new_mode = (mode.value & ~0x0040) | 0x0080
            kernel32.SetConsoleMode(h_stdin, new_mode)
    except Exception:
        pass


def main() -> None:
    """CLI entrypoint for running the Fiyat Alarm Botu."""
    disable_windows_quick_edit()
    setup_colored_logging(level=logging.INFO)

    args = parse_args(sys.argv[1:])

    # Supervisor mode check: If executed directly without batch supervisor,
    # wrap in a Python supervisor process so hot-reload works in plain terminal too.
    is_pytest = "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None
    is_supervised = os.environ.get("BOT_SUPERVISED") == "1"
    if not is_supervised and not args.single_run and not is_pytest:
        env = os.environ.copy()
        env["BOT_SUPERVISED"] = "1"
        while True:
            try:
                ret = subprocess.call([sys.executable] + sys.argv, env=env)
                if ret == 42:
                    continue
                sys.exit(ret)
            except KeyboardInterrupt:
                sys.exit(0)

    engine = PriceTrackerEngine(config_path=args.config, db_path=args.db)

    if not engine.notifier.is_configured():
        logger.warning(
            "UYARI: Telegram bot yapılandırılmamış (bot_token veya chat_id boş). "
            "Bildirimler gönderilmeyecektir. Yapılandırma için 'python -m fiyat_alarm_botu.setup_telegram' çalıştırın."
        )

    if args.single_run:
        logger.info(f"Tek seferlik tarama modu (--single-run) devrede ({'Sıralı' if args.sync else 'AsyncIO Turbo'}).")
        t0 = time.time()
        if args.sync:
            stats = engine.run_cycle()
        else:
            stats = asyncio.run(engine.run_cycle_async())
        elapsed = stats.get("duration_seconds", time.time() - t0)
        engine.ui.log_cycle_summary(
            cycle_num=1,
            elapsed=elapsed,
            products=stats['scanned_products'],
            drops=stats['price_drops'],
            errors=stats['errors'],
        )
        logger.info(f"Tek seferlik tarama başarıyla tamamlandı (Süre: {elapsed:.1f} sn): {stats}")
    else:
        engine.run_forever(use_async=not args.sync)


if __name__ == "__main__":
    main()
