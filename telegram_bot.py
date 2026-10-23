"""
Two-Way Interactive Telegram Bot Service for Fiyat Alarm Botu v2.
Listens for user commands via Telegram Bot API long-polling (/getUpdates),
authorizes chat IDs, and executes management operations:
- /durum: Reports engine status and product count.
- /liste: Lists tracked products and current prices.
- /ara <kelime>: Searches database for products matching keyword.
- /ekle <url> [hedef_fiyat]: Dynamically adds custom URL to tracking list.
- /sil <id_veya_url>: Deletes product from tracking database.
- /alarm <kelime> <fiyat>: Adds instant target sniper price drop alert.
- /alarmlar: Lists active target sniper alarms.
- /yardim, /start: Displays command guide.
"""

import asyncio
import html
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

import requests

from database import Database
from notifier import TelegramNotifier

try:
    from chart_generator import generate_price_chart
    from analytics import analyze_discount
except ImportError:
    from .chart_generator import generate_price_chart
    from .analytics import analyze_discount

logger = logging.getLogger("fiyat_alarm_botu.telegram_bot")


class TelegramBotService:
    """Handles incoming Telegram messages, commands, and interactive bot operations."""

    SUPPORTED_DOMAINS = [
        "vatanbilgisayar.com",
        "mediamarkt.com.tr",
        "teknosa.com",
        "amazon.com.tr",
        "amazon.com",
        "incehesap.com",
    ]

    def __init__(
        self,
        notifier: TelegramNotifier,
        db: Database,
        engine: Optional[Any] = None,
    ) -> None:
        self.notifier = notifier
        self.db = db
        self.engine = engine
        self._target_alerts: List[Dict[str, Any]] = []
        if self.engine and hasattr(self.engine, "target_alerts"):
            self._target_alerts = self.engine.target_alerts

    def is_authorized(self, chat_id: Union[int, str]) -> bool:
        """Verifies if incoming chat_id matches the authorized owner chat_id configured in settings."""
        if not self.notifier.chat_id:
            return False
        return str(chat_id).strip() == str(self.notifier.chat_id).strip()

    def handle_message(self, chat_id: Union[int, str], text: str) -> str:
        """
        Parses incoming message text, verifies authorization, routes to command handlers,
        and returns formatted response string.
        """
        if not self.is_authorized(chat_id):
            logger.warning(f"Unauthorized access attempt from chat_id: {chat_id}")
            return "⛔ <b>Yetkisiz Erişim:</b> Bu bot kişisel fiyat takip botudur. Yalnızca yetkili kullanıcı komut çalıştırabilir."

        raw_text = (text or "").strip()
        if not raw_text.startswith("/"):
            return "💡 Komut çalıştırmak için <code>/</code> ile başlayın. Kullanılabilir komutlar için: /yardim"

        parts = raw_text.split()
        cmd = parts[0].lower().split("@")[0]  # strip bot username if present, e.g. /durum@bot_name
        args = parts[1:]

        if cmd in ("/start", "/yardim", "/help"):
            return self._cmd_help()
        elif cmd == "/durum":
            return self._cmd_durum()
        elif cmd == "/liste":
            return self._cmd_liste(args)
        elif cmd == "/ara":
            return self._cmd_ara(args)
        elif cmd == "/ekle":
            return self._cmd_ekle(args)
        elif cmd == "/sil":
            return self._cmd_sil(args)
        elif cmd == "/alarm":
            return self._cmd_alarm(args)
        elif cmd == "/alarmlar":
            return self._cmd_alarmlar()
        elif cmd == "/grafik":
            return self._cmd_grafik(args)
        elif cmd == "/analiz":
            return self._cmd_analiz(args)
        else:
            return "❓ Bilinmeyen komut. Kullanabileceğiniz komut listesi için /yardim yazabilirsiniz."

    def _cmd_help(self) -> str:
        return (
            "🤖 <b>Fiyat Alarm Botu v2 Komut Rehberi</b>\n\n"
            "📊 <b>/durum</b> - Botun anlık çalışma durumunu ve kayıtlı ürün sayısını gösterir.\n"
            "📋 <b>/liste</b> [sayfa] - Takip edilen ürünleri ve güncel fiyatlarını listeler.\n"
            "🔍 <b>/ara &lt;kelime&gt;</b> - Veritabanındaki ürünler arasında arama yapar.\n"
            "➕ <b>/ekle &lt;url&gt; [hedef_fiyat]</b> - Yeni bir ürün veya kategori linkini takibe ekler.\n"
            "🗑️ <b>/sil &lt;id veya url&gt;</b> - Ürünü veya takip linkini sistemden siler.\n"
            "🎯 <b>/alarm &lt;kelime&gt; &lt;hedef_fiyat&gt;</b> - Özel fiyat avcısı kuralı tanımlar.\n"
            "⚡ <b>/alarmlar</b> - Tanımlı hedef fiyat alarmlarını listeler.\n"
            "📈 <b>/grafik &lt;id veya url&gt;</b> - Ürünün fiyat değişim grafiğini çizip fotoğraf olarak gönderir.\n"
            "🔬 <b>/analiz &lt;id veya url&gt;</b> - Medyan fiyat ve sahte indirim analizini raporlar.\n"
            "❓ <b>/yardim</b> - Bu yardım mesajını görüntüler."
        )

    def _cmd_durum(self) -> str:
        count = len(self.db.get_all_products())
        custom_targets = len(self.db.get_custom_targets())
        alarms_count = len(self._target_alerts)

        status_text = (
            "🟢 <b>Fiyat Alarm Botu Durumu: AKTİF</b>\n\n"
            f"📦 <b>Kayıtlı Ürün:</b> {count}\n"
            f"🎯 <b>Özel Takip Linki:</b> {custom_targets}\n"
            f"⚡ <b>Aktif Hedef Alarm:</b> {alarms_count}\n"
            "🏪 <b>Mağazalar:</b> Vatan, MediaMarkt, Teknosa, Amazon\n"
            "🚀 <b>Motor:</b> v2 AsyncIO Turbo\n"
            "🛡️ <b>Veritabanı:</b> SQLite WAL Modu Aktif"
        )
        return status_text

    def _cmd_liste(self, args: List[str]) -> str:
        products = self.db.get_all_products()
        if not products:
            return "📭 Henüz kayıtlı ürün bulunmuyor. Tarama döngüsü bekleniyor veya /ekle ile ürün ekleyebilirsiniz."

        page = 1
        page_size = 8
        if args and args[0].isdigit():
            page = max(1, int(args[0]))

        total_pages = (len(products) + page_size - 1) // page_size
        page = min(page, total_pages)
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        current_batch = products[start_idx:end_idx]

        lines = [f"📋 <b>Takip Edilen Ürünler (Sayfa {page}/{total_pages}):</b>\n"]
        for p in current_batch:
            title_escaped = html.escape(str(p["title"])[:55], quote=False)
            store = html.escape(str(p.get("store", "Vatan")), quote=False)
            price_str = self.notifier.format_price(p["current_price"])
            url = html.escape(str(p["url"]), quote=True)
            stock_tag = "" if p.get("is_in_stock", 1) else " <i>(Tükendi)</i>"
            lines.append(
                f"• [#{p['id']}] <a href=\"{url}\"><b>{title_escaped}</b></a>\n"
                f"  🏪 {store} | 💰 <b>{price_str}</b>{stock_tag}"
            )

        if total_pages > 1:
            lines.append(f"\n💡 Diğer sayfalar için: <code>/liste {page + 1 if page < total_pages else 1}</code>")

        return "\n".join(lines)

    def _cmd_ara(self, args: List[str]) -> str:
        if not args:
            return "⚠️ Lütfen aramak istediğiniz kelimeyi girin. Örnek: <code>/ara RTX 5080</code>"

        query = " ".join(args).strip()
        results = self.db.search_products(query, limit=10)
        if not results:
            return f"🔍 <b>'{html.escape(query)}'</b> aramasıyla eşleşen ürün bulunamadı."

        lines = [f"🔍 <b>'{html.escape(query)}' için bulunan sonuçlar ({len(results)} ürün):</b>\n"]
        for p in results:
            title_escaped = html.escape(str(p["title"])[:60], quote=False)
            store = html.escape(str(p.get("store", "Vatan")), quote=False)
            price_str = self.notifier.format_price(p["current_price"])
            url = html.escape(str(p["url"]), quote=True)
            lines.append(
                f"• [#{p['id']}] <a href=\"{url}\"><b>{title_escaped}</b></a>\n"
                f"  🏪 {store} | 💰 <b>{price_str}</b>"
            )

        return "\n".join(lines)

    def _cmd_grafik(self, args: List[str]) -> str:
        if not args:
            return "⚠️ Lütfen grafiğini görmek istediğiniz ürünün ID numarasını girin. Örnek: <code>/grafik 5</code>"

        identifier = args[0].strip()
        prod = None
        if identifier.isdigit():
            all_prods = self.db.get_all_products()
            for p in all_prods:
                if p["id"] == int(identifier):
                    prod = p
                    break
        else:
            prod = self.db.get_product_by_url(identifier)

        if not prod:
            return f"❌ <b>[#{html.escape(identifier)}]</b> numaralı ürün veritabanında bulunamadı."

        history = self.db.get_product_history(prod["id"])
        png_bytes = generate_price_chart(prod, history)

        caption = (
            f"📈 <b>{html.escape(prod['title'][:50])}</b>\n"
            f"🏪 <b>Mağaza:</b> {html.escape(prod.get('store', 'Vatan'))}\n"
            f"💰 <b>Güncel:</b> {self.notifier.format_price(prod['current_price'])}\n"
            f"🏆 <b>Dip Fiyat:</b> {self.notifier.format_price(prod.get('lowest_price', prod['current_price']))}"
        )
        self.notifier.send_photo(photo_bytes=png_bytes, caption=caption, parse_mode="HTML")
        return "📊 Ürünün fiyat değişim grafiği hazırlandı ve gönderildi."

    def _cmd_analiz(self, args: List[str]) -> str:
        if not args:
            return "⚠️ Lütfen analiz etmek istediğiniz ürünün ID numarasını girin. Örnek: <code>/analiz 5</code>"

        identifier = args[0].strip()
        prod = None
        if identifier.isdigit():
            all_prods = self.db.get_all_products()
            for p in all_prods:
                if p["id"] == int(identifier):
                    prod = p
                    break
        else:
            prod = self.db.get_product_by_url(identifier)

        if not prod:
            return f"❌ <b>[#{html.escape(identifier)}]</b> numaralı ürün veritabanında bulunamadı."

        analysis = analyze_discount(
            db=self.db,
            product_id=prod["id"],
            new_price=float(prod["current_price"]),
            claimed_old_price=float(prod.get("normal_price") or prod["current_price"]),
        )

        title_esc = html.escape(prod["title"][:60])
        store = html.escape(prod.get("store", "Vatan"))
        lines = [
            f"🔬 <b>FİYAT VE İNDİRİM ANALİZİ</b>\n",
            f"📦 <b>Ürün:</b> {title_esc}",
            f"🏪 <b>Mağaza:</b> {store}",
            f"💰 <b>Güncel Fiyat:</b> {self.notifier.format_price(analysis['new_price'])}",
            f"📊 <b>Piyasa Medyanı:</b> {self.notifier.format_price(analysis['median_price'])}",
            f"🏆 <b>Görülen En Düşük (Dip):</b> {self.notifier.format_price(analysis['all_time_lowest'])}",
            f"📈 <b>Kayıtlı Fiyat Sayısı:</b> {analysis['history_count']} adet\n",
            f"🎯 <b>Hüküm:</b>\n{analysis['verdict']}",
        ]
        return "\n".join(lines)

    def _cmd_ekle(self, args: List[str]) -> str:
        if not args:
            return (
                "⚠️ Lütfen eklemek istediğiniz linki belirtin.\n"
                "Kullanım: <code>/ekle &lt;link&gt; [hedef_fiyat]</code>\n"
                "Örnek: <code>/ekle https://www.vatanbilgisayar.com/item.html 25000</code>"
            )

        url = args[0].strip()
        target_price: Optional[float] = None
        if len(args) > 1:
            try:
                # Sanitize numeric string (e.g. 25.000 -> 25000)
                clean_num = args[1].replace(".", "").replace(",", ".")
                target_price = float(clean_num)
            except ValueError:
                target_price = None

        # Validate URL domain
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        is_supported = any(sup in domain for sup in self.SUPPORTED_DOMAINS)
        if not is_supported or not url.startswith("http"):
            return (
                "❌ <b>Desteklenmeyen veya geçersiz mağaza linki!</b>\n\n"
                "Desteklenen mağazalar:\n"
                "• Vatan Bilgisayar (vatanbilgisayar.com)\n"
                "• MediaMarkt (mediamarkt.com.tr)\n"
                "• Teknosa (teknosa.com)\n"
                "• Amazon Türkiye (amazon.com.tr)"
            )

        # Store in database custom_targets
        added = self.db.add_custom_target(url=url, target_price=target_price)
        if not added:
            return "ℹ️ Bu link zaten takip listenizde mevcut."

        # Dynamically inject into running engine targets
        if self.engine:
            self.engine.products.append({"url": url, "category": "Özel Takip", "notify_restock": True})
            if target_price:
                self.engine.target_alerts.append({
                    "keyword": parsed.path.split("/")[-1].replace(".html", "").replace("-", " "),
                    "max_price": target_price,
                    "label": "Kullanıcı Hedefi",
                })

        price_msg = f"\n🎯 <b>Hedef Fiyat Alarmı:</b> {self.notifier.format_price(target_price)}" if target_price else ""
        return (
            "✅ <b>Yeni Link Takibe Eklendi!</b>\n\n"
            f"🔗 <b>Link:</b> {html.escape(url, quote=True)}"
            f"{price_msg}\n"
            "⚡ Bir sonraki tarama döngüsünde taranarak sisteme kaydedilecektir."
        )

    def _cmd_sil(self, args: List[str]) -> str:
        if not args:
            return "⚠️ Lütfen silinecek ürünün ID numarasını veya linkini girin. Örnek: <code>/sil 42</code>"

        identifier = args[0].strip()
        deleted_prod = self.db.delete_product(identifier)
        deleted_custom = self.db.delete_custom_target(identifier)

        if deleted_prod or deleted_custom:
            return f"✅ <b>[#{html.escape(identifier)}]</b> başarıyla takip listesinden ve veritabanından silindi."
        else:
            return f"❌ <b>[#{html.escape(identifier)}]</b> numaralı ürün veya link veritabanında bulunamadı."

    def _cmd_alarm(self, args: List[str]) -> str:
        if len(args) < 2:
            return (
                "⚠️ Lütfen arama kelimesi ve hedef tavan fiyatı belirtin.\n"
                "Kullanım: <code>/alarm &lt;kelime&gt; &lt;hedef_fiyat&gt;</code>\n"
                "Örnek: <code>/alarm 5070 35000</code>"
            )

        keyword = " ".join(args[:-1]).strip()
        try:
            price_val = float(args[-1].replace(".", "").replace(",", "."))
        except ValueError:
            return "❌ Geçersiz fiyat değeri. Örnek kullanım: <code>/alarm RTX 5080 50000</code>"

        rule = {
            "keyword": keyword,
            "max_price": price_val,
            "label": f"Özel Alarm: {keyword}",
        }
        self._target_alerts.append(rule)
        if self.engine and hasattr(self.engine, "target_alerts") and rule not in self.engine.target_alerts:
            self.engine.target_alerts.append(rule)

        return (
            "🎯 <b>Hedef Fiyat Avcısı Alarmı Kuruldu!</b>\n\n"
            f"🔍 <b>Aranan Kelime:</b> {html.escape(keyword)}\n"
            f"💰 <b>Hedef Tavan Fiyat:</b> {self.notifier.format_price(price_val)}\n\n"
            "⚡ Bu kelimeyi içeren herhangi bir ürün belirtilen fiyatın altına düştüğünde anında acil bildirim alacaksınız!"
        )

    def _cmd_alarmlar(self) -> str:
        if not self._target_alerts:
            return "📭 Tanımlı aktif bir hedef fiyat alarmı bulunmuyor. /alarm ile yeni alarm ekleyebilirsiniz."

        lines = ["🎯 <b>Aktif Hedef Fiyat Avcısı Alarmları:</b>\n"]
        for idx, rule in enumerate(self._target_alerts, 1):
            kw = html.escape(str(rule.get("keyword", "")))
            max_p = self.notifier.format_price(rule.get("max_price", 0))
            lines.append(f"{idx}. 🔍 <b>{kw}</b> ➔ Tavan: <b>{max_p}</b>")

        return "\n".join(lines)

    def poll_updates_once(self, offset: int = 0) -> int:
        """
        Polls Telegram Bot API for new messages (one iteration),
        handles incoming authorized commands, replies with responses,
        and returns the next offset ID.
        """
        if not self.notifier.is_configured():
            return offset

        url = f"https://api.telegram.org/bot{self.notifier.bot_token}/getUpdates"
        params = {"offset": offset, "timeout": 5}

        try:
            resp = self.notifier.session.get(url, params=params, timeout=10)
            if resp.status_code != 200:
                logger.debug(f"getUpdates returned status {resp.status_code}")
                return offset

            data = resp.json()
            if not data.get("ok"):
                return offset

            updates = data.get("result", [])
            next_offset = offset

            for update in updates:
                update_id = update.get("update_id", 0)
                next_offset = max(next_offset, update_id + 1)

                message = update.get("message") or update.get("edited_message")
                if not message:
                    continue

                chat = message.get("chat", {})
                chat_id = chat.get("id")
                text = message.get("text", "")
                if not text or chat_id is None:
                    continue

                # Process command
                reply_text = self.handle_message(chat_id=chat_id, text=text)
                if reply_text:
                    self.notifier.send_message(reply_text, parse_mode="HTML")

            return next_offset

        except Exception as e:
            logger.debug(f"Telegram polling error: {e}")
            return offset

    async def run_listener_async(self, stop_event: Optional[asyncio.Event] = None) -> None:
        """
        Asynchronous long-polling loop that runs concurrently alongside the engine scheduler.
        """
        logger.info("Telegram komut dinleyici (Phase 2 Listener) başlatıldı.")
        offset = 0
        while stop_event is None or not stop_event.is_set():
            try:
                offset = await asyncio.to_thread(self.poll_updates_once, offset)
            except Exception as e:
                logger.debug(f"Error in async Telegram listener: {e}")
            await asyncio.sleep(1.0)
