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

try:
    from .database import Database
    from .notifier import TelegramNotifier
    from .chart_generator import generate_price_chart
    from .analytics import analyze_discount
except (ImportError, ValueError):
    try:
        from database import Database
        from notifier import TelegramNotifier
        from chart_generator import generate_price_chart
        from analytics import analyze_discount
    except (ImportError, ValueError):
        from fiyat_alarm_botu.database import Database
        from fiyat_alarm_botu.notifier import TelegramNotifier
        from fiyat_alarm_botu.chart_generator import generate_price_chart
        from fiyat_alarm_botu.analytics import analyze_discount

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
        "itopya.com",
        "gaming.gen.tr",
        "tebilon.com",
        "sinerji.gen.tr",
        "hepsiburada.com",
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
        self.polling_session = requests.Session()
        self._target_alerts: List[Dict[str, Any]] = []
        if self.engine and hasattr(self.engine, "target_alerts"):
            self._target_alerts = self.engine.target_alerts

    def is_authorized(self, chat_id: Union[int, str]) -> bool:
        """Verifies if incoming chat_id matches the authorized owner chat_id configured in settings."""
        if not self.notifier.chat_id:
            return False
        return str(chat_id).strip() == str(self.notifier.chat_id).strip()

    def handle_command(self, text: str, chat_id: Union[int, str]) -> str:
        return self.handle_message(chat_id=chat_id, text=text)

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
            return self._cmd_grafik(chat_id, args)
        elif cmd == "/analiz":
            return self._cmd_analiz(args)
        elif cmd in ("/firsatlar", "/fırsatlar"):
            return self._cmd_firsatlar(args)
        elif cmd in ("/ozet", "/özet"):
            return self._cmd_ozet()
        else:
            return f"❓ Bilinmeyen komut: <code>{html.escape(cmd)}</code>\nKullanılabilir komutlar için: /yardim"

    def _cmd_help(self) -> str:
        return (
            "🤖 <b>Fiyat Alarm Botu v2 - Komut Rehberi</b>\n\n"
            "📊 <b>Durum & Bilgi:</b>\n"
            "• /durum - Botun anlık çalışma durumu, taranan ürün sayısı ve motor bilgisi.\n"
            "• /liste [adet] - Takip edilen son ürünleri ve güncel fiyatlarını listeler.\n"
            "• /ara &lt;kelime&gt; - Veritabanındaki ürünlerde arama yapar (örn: <code>/ara 5090</code>).\n"
            "• /grafik &lt;ürün_id&gt; - Belirtilen ürünün fiyat geçmişi grafiğini görsel olarak çizer.\n\n"
            "🎯 <b>Hedef Fiyat & Sniper Alarmları:</b>\n"
            "• /alarm &lt;kelime&gt; &lt;fiyat&gt; - Hedef fiyat alarmı ekler (örn: <code>/alarm 5080 90000</code>).\n"
            "• /alarmlar - Aktif sniper hedef fiyat alarmlarını listeler.\n\n"
            "⚙️ <b>Ürün Takibi Yönetimi:</b>\n"
            "• /ekle &lt;url&gt; [hedef_fiyat] - Yeni bir kategori veya ürün linkini dinamik takibe alır.\n"
            "• /sil &lt;id_veya_url&gt; - Bir ürünü veya linki takipten çıkarır.\n"
            "• /yardim - Bu yardım menüsünü görüntüler."
        )

    def _cmd_durum(self) -> str:
        products = self.db.get_all_products()
        prod_count = len(products)
        custom_targets = self.db.get_custom_targets()
        custom_count = len(custom_targets)

        # Store breakdown
        stores: Dict[str, int] = {}
        in_stock_count = 0
        for p in products:
            s = p.get("store") or "Diğer"
            stores[s] = stores.get(s, 0) + 1
            if p.get("is_in_stock"):
                in_stock_count += 1

        store_summary = ", ".join(f"{s}: {c}" for s, c in sorted(stores.items())) or "Henüz veri yok"

        cycle_info = "Aktif (AsyncIO Turbo)"
        interval_info = "3 dakika"
        duration_info = "Henüz tamamlanmadı"
        if self.engine:
            if hasattr(self.engine, "interval_seconds"):
                interval_info = f"{self.engine.interval_seconds // 60} dakika"
            if getattr(self.engine, "last_cycle_duration", 0) > 0:
                duration_info = f"{self.engine.last_cycle_duration:.1f} saniye"

        return (
            "🟢 <b>FİYAT ALARM BOTU - SİSTEM DURUMU</b>\n\n"
            f"📦 <b>Toplam Takip Edilen Ürün:</b> {prod_count}\n"
            f"✅ <b>Stokta Olanlar:</b> {in_stock_count} / {prod_count}\n"
            f"🔗 <b>Dinamik Eklenen Linkler:</b> {custom_count}\n"
            f"🎯 <b>Sniper Alarmları:</b> {len(self._target_alerts)}\n\n"
            f"🏪 <b>Mağaza Dağılımı:</b>\n{html.escape(store_summary)}\n\n"
            f"⚡ <b>Çalışma Modu:</b> {cycle_info}\n"
            f"⏱️ <b>Son Tarama Süresi:</b> {duration_info}\n"
            f"⏳ <b>Tarama Aralığı:</b> {interval_info}"
        )

    def _cmd_liste(self, args: List[str]) -> str:
        limit = 10
        if args and args[0].isdigit():
            limit = min(30, max(1, int(args[0])))

        products = self.db.get_all_products()
        if not products:
            return "📭 Veritabanında henüz kayıtlı ürün bulunmuyor. İlk tarama döngüsünü bekleyin."

        slice_prods = products[:limit]
        lines = [f"📋 <b>Takip Edilen Son {len(slice_prods)} Ürün (Toplam: {len(products)}):</b>\n"]

        for idx, p in enumerate(slice_prods, 1):
            title = p.get("title", "İsimsiz Ürün")
            if len(title) > 38:
                title = title[:35] + "..."
            store = p.get("store", "Mağaza")
            cur_p = self.notifier.format_price(p.get("current_price"))
            stock_badge = "✅" if p.get("is_in_stock") else "❌ Stok Yok"
            url = p.get("url", "")
            lines.append(
                f"{idx}. [{p.get('id')}] <b><a href=\"{url}\">{html.escape(title)}</a></b>\n"
                f"   🏪 {html.escape(store)} | 💰 <b>{cur_p}</b> | {stock_badge}"
            )

        return "\n".join(lines)

    def _cmd_ara(self, args: List[str]) -> str:
        if not args:
            return "⚠️ <b>Hatalı Kullanım:</b> Lütfen aramak istediğiniz kelimeyi girin.\nÖrnek: <code>/ara 5090</code> veya <code>/ara oled monitor</code>"

        query = " ".join(args).strip()
        results = self.db.search_products(query, limit=10)

        if not results:
            return f"🔍 <code>{html.escape(query)}</code> kelimesiyle eşleşen herhangi bir ürün bulunamadı."

        lines = [f"🔍 <b>'{html.escape(query)}' için bulunan {len(results)} ürün:</b>\n"]
        for idx, p in enumerate(results, 1):
            title = p.get("title", "")
            if len(title) > 40:
                title = title[:37] + "..."
            store = p.get("store", "")
            cur_p = self.notifier.format_price(p.get("current_price"))
            lowest = self.notifier.format_price(p.get("lowest_price"))
            url = p.get("url", "")
            lines.append(
                f"{idx}. [{p.get('id')}] <b><a href=\"{url}\">{html.escape(title)}</a></b>\n"
                f"   🏪 {html.escape(store)} | 💰 Güncel: <b>{cur_p}</b> (Dip: {lowest})"
            )

        return "\n".join(lines)

    def _cmd_grafik(self, chat_id: Union[int, str], args: List[str]) -> str:
        if not args or not args[0].isdigit():
            return "⚠️ <b>Hatalı Kullanım:</b> Lütfen ürünün ID numarasını girin.\nÖrnek: <code>/grafik 12</code> (/ara ile ürün ID'sini bulabilirsiniz)."

        product_id = int(args[0])
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
            row = cursor.fetchone()
            if not row:
                return f"❌ ID: <code>{product_id}</code> olan ürün bulunamadı."
            product = dict(row)

        history = self.db.get_product_history(product_id)
        try:
            chart_bytes = generate_price_chart(product, history)
            title = html.escape(product.get("title", ""))
            caption = (
                f"📈 <b>{title}</b>\n\n"
                f"🏪 <b>Mağaza:</b> {html.escape(product.get('store', ''))}\n"
                f"💰 <b>Güncel Fiyat:</b> {self.notifier.format_price(product.get('current_price'))}\n"
                f"⭐ <b>Tarihi En Düşük:</b> {self.notifier.format_price(product.get('lowest_price'))}\n"
                f"📊 <b>Kayıtlı Fiyat Hareketi:</b> {len(history)} kez"
            )
            self.notifier.send_photo(photo_bytes=chart_bytes, caption=caption, parse_mode="HTML")
            return "📈 Fiyat geçmişi grafiği başarıyla hazırlandı ve gönderildi."
        except Exception as e:
            logger.error(f"Grafik çizilirken hata oluştu: {e}")
            return f"❌ Grafik oluşturulurken hata meydana geldi: {e}"

    def _cmd_analiz(self, args: List[str]) -> str:
        if not args or not args[0].isdigit():
            return "⚠️ <b>Hatalı Kullanım:</b> Lütfen ürünün ID numarasını girin.\nÖrnek: <code>/analiz 12</code>"

        product_id = int(args[0])
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
            row = cursor.fetchone()
            if not row:
                return f"❌ ID: <code>{product_id}</code> olan ürün bulunamadı."
            product = dict(row)

        cur_price = float(product.get("current_price") or 0.0)
        norm_price = float(product.get("normal_price") or cur_price)
        analysis = analyze_discount(
            db=self.db,
            product_id=product_id,
            new_price=cur_price,
            claimed_old_price=norm_price,
        )

        title = html.escape(product.get("title", ""))
        med_str = self.notifier.format_price(analysis["median_price"])
        lowest_str = self.notifier.format_price(analysis["all_time_lowest"])
        cur_str = self.notifier.format_price(cur_price)

        return (
            f"📊 <b>Fiyat Analizi:</b> {title}\n\n"
            f"🏪 <b>Mağaza:</b> {html.escape(product.get('store', ''))}\n"
            f"💰 <b>Güncel Fiyat:</b> {cur_str}\n"
            f"📈 <b>Piyasa Medyan Fiyatı:</b> {med_str}\n"
            f"⭐ <b>Tarihi En Düşük (Dip):</b> {lowest_str}\n\n"
            f"{analysis['verdict']}"
        )

    def _cmd_ekle(self, args: List[str]) -> str:
        if not args:
            return (
                "⚠️ <b>Hatalı Kullanım:</b> Lütfen eklenecek linki belirtin.\n"
                "Örnek: <code>/ekle https://www.vatanbilgisayar.com/... 45000</code>"
            )

        raw_url = args[0].strip()
        parsed = urlparse(raw_url)
        if not parsed.scheme or not parsed.netloc:
            return "❌ Geçersiz URL formatı. Lütfen tam linki (https://...) girin."

        matched_domain = any(d in parsed.netloc.lower() for d in self.SUPPORTED_DOMAINS)
        if not matched_domain:
            supported = ", ".join(self.SUPPORTED_DOMAINS)
            return f"❌ Desteklenmeyen mağaza domaini. Desteklenenler:\n<code>{supported}</code>"

        target_price = None
        if len(args) > 1:
            clean_p = args[1].replace(".", "").replace(",", ".").replace("TL", "").strip()
            try:
                target_price = float(clean_p)
            except ValueError:
                pass

        category = "Özel Takip"
        success = self.db.add_custom_target(url=raw_url, category=category, target_price=target_price)
        if not success:
            return "⚠️ Bu URL zaten takip listenizde kayıtlı."

        tp_str = f" (Hedef Tavan: <b>{self.notifier.format_price(target_price)}</b>)" if target_price else ""
        return (
            f"✅ <b>Yeni Link Başarıyla Takibe Eklendi!</b>{tp_str}\n\n"
            f"🔗 <a href=\"{raw_url}\">{html.escape(raw_url)}</a>\n\n"
            "⚡ Bot sonraki tarama döngüsünde bu linki otomatik olarak tarayacak ve veritabanına işleyecektir."
        )

    def _cmd_sil(self, args: List[str]) -> str:
        if not args:
            return "⚠️ <b>Hatalı Kullanım:</b> Lütfen silinecek ürünün ID numarasını veya tam URL linkini girin.\nÖrnek: <code>/sil 45</code> veya <code>/sil https://...</code>"

        target = args[0].strip()
        deleted_prod = self.db.delete_product(target)
        deleted_custom = self.db.delete_custom_target(target)

        if deleted_prod or deleted_custom:
            return f"🗑️ <b>Başarıyla Silindi:</b> <code>{html.escape(target)}</code> takipten çıkarıldı."
        else:
            return f"❌ <code>{html.escape(target)}</code> bulunamadı. ID veya URL'yi kontrol edin."

    def _cmd_alarm(self, args: List[str]) -> str:
        if len(args) < 2:
            return (
                "⚠️ <b>Hatalı Kullanım:</b> Lütfen aranan anahtar kelimeyi ve hedef tavan fiyatı girin.\n"
                "Örnek: <code>/alarm 5080 90000</code>\n"
                "Örnek: <code>/alarm 7800x3d 13500</code>"
            )

        keyword = args[0].strip()
        price_str = args[1].replace(".", "").replace(",", ".").replace("TL", "").strip()
        try:
            price_val = float(price_str)
        except ValueError:
            return "❌ Geçersiz fiyat değeri. Örnek: <code>/alarm 5080 95000</code>"

        rule = {
            "keyword": keyword,
            "max_price": price_val,
            "label": f"{keyword.upper()} Avcısı",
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


    def answer_callback_query(
        self,
        callback_query_id: str,
        text: Optional[str] = None,
        show_alert: bool = False,
    ) -> bool:
        """Sends acknowledgement to Telegram for an inline button click."""
        if not self.notifier.is_configured():
            return False
        url = f"https://api.telegram.org/bot{self.notifier.bot_token}/answerCallbackQuery"
        payload = {"callback_query_id": callback_query_id, "show_alert": show_alert}
        if text:
            payload["text"] = text
        session = getattr(self.notifier, "session", None) or self.polling_session
        try:
            resp = session.post(url, json=payload, timeout=8)
            return resp.status_code == 200
        except Exception as e:
            logger.debug(f"answerCallbackQuery error: {e}")
            return False

    def process_callback_query(self, callback_query: Dict[str, Any]) -> None:
        """Handles incoming button clicks (chart generation, muting product)."""
        cb_id = str(callback_query.get("id") or "")
        from_user = callback_query.get("from") or {}
        chat_id = from_user.get("id")
        if not chat_id:
            chat_id = callback_query.get("message", {}).get("chat", {}).get("id")

        if not self.is_authorized(chat_id):
            self.answer_callback_query(cb_id, text="Yetkisiz erişim!", show_alert=True)
            return

        data = str(callback_query.get("data") or "")

        if data.startswith("mute:"):
            try:
                prod_id = int(data.split(":")[1])
                prod = self.db.get_product_by_id(prod_id)
                self.db.mute_product(prod_id)
                self.answer_callback_query(cb_id, text="Ürün sessize alındı 🔕")
                title = prod.get("title", f"Ürün #{prod_id}") if prod else f"Ürün #{prod_id}"
                self.notifier.send_message(
                    f"🔕 <b>{html.escape(title)}</b> sessize alındı.\nBu ürün için artık fiyat düşüş bildirimi gönderilmeyecek."
                )
            except Exception as e:
                logger.error(f"Error muting product: {e}")
                self.answer_callback_query(cb_id, text="Hata oluştu.")

        elif data.startswith("chart:"):
            try:
                prod_id = int(data.split(":")[1])
                prod = self.db.get_product_by_id(prod_id)
                self.answer_callback_query(cb_id, text="Fiyat grafiği hazırlanıyor 📊")
                title = prod.get("title", f"Ürün #{prod_id}") if prod else f"Ürün #{prod_id}"
                if prod:
                    history = self.db.get_product_history(prod_id)
                    chart_bytes = generate_price_chart(prod, history)
                else:
                    chart_bytes = None
                if chart_bytes:
                    caption = f"📊 <b>{html.escape(title)}</b>\nFiyat Değişim Geçmişi"
                    self.notifier.send_photo(chart_bytes, caption=caption)
                else:
                    self.notifier.send_message(f"ℹ️ <b>{html.escape(title)}</b> için henüz yeterli grafik verisi yok.")
            except Exception as e:
                logger.error(f"Error generating chart from callback: {e}")
                self.answer_callback_query(cb_id, text="Grafik üretilemedi.")

    def _cmd_firsatlar(self, args: List[str]) -> str:
        """Lists top deals recorded in the database."""
        limit = 10
        if args and args[0].isdigit():
            limit = min(20, max(1, int(args[0])))
        deals = self.db.get_top_discounts(limit=limit, hours=24)
        if not deals:
            return "📭 <b>Fırsat Bulunamadı:</b> Şu anda veritabanında aktif indirimli ürün bulunmuyor."

        lines = [f"🔥 <b>GÜNÜN EN BÜYÜK FIRSATLARI (TOP {len(deals)})</b> 🔥\n"]
        for idx, d in enumerate(deals, 1):
            title = d.get("title", "İsimsiz Ürün")
            if len(title) > 40:
                title = title[:37] + "..."
            store = d.get("store", "Mağaza")
            cur_p = self.notifier.format_price(d.get("current_price"))
            saving = self.notifier.format_price(d.get("saving"))
            pct = d.get("discount_pct", 0.0)
            url = d.get("url", "")
            lines.append(
                f"{idx}. <b><a href=\"{url}\">{html.escape(title)}</a></b>\n"
                f"   🏪 {html.escape(store)} | 💰 <b>{cur_p}</b> (İndirim: -{saving} | %{pct:.1f})\n"
            )
        return "\n".join(lines)

    def _cmd_ozet(self) -> str:
        return self._cmd_durum()

    def poll_updates_once(self, offset: int = 0) -> int:
        """
        Polls Telegram Bot API for new messages (one iteration) using dedicated polling session,
        handles incoming authorized commands, replies with responses,
        and returns the next offset ID.
        """
        if not self.notifier.is_configured():
            return offset

        url = f"https://api.telegram.org/bot{self.notifier.bot_token}/getUpdates"
        params = {"offset": offset, "timeout": 5}

        session = getattr(self.notifier, "session", None) or self.polling_session
        try:
            resp = session.get(url, params=params, timeout=10)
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

                callback_query = update.get("callback_query")
                if callback_query:
                    self.process_callback_query(callback_query)
                    continue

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
