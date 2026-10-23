"""
Telegram Notification Module for Fiyat Alarm Botu.
Handles formatted HTML alerts for price drops, night campaigns,
record lowest prices, new product discoveries, and restock alerts.
"""

import html
import logging
from typing import Any, Dict, Optional, Union
import requests

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Sends structured HTML notification messages to a configured Telegram chat."""

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        session: Optional[requests.Session] = None
    ) -> None:
        self.bot_token = (bot_token or "").strip()
        self.chat_id = str(chat_id or "").strip()
        self.session = session or requests.Session()

    def is_configured(self) -> bool:
        """
        Validates if bot_token and chat_id are present and not default placeholders.
        Returns False if either is empty or contains placeholder identifiers like 'YOUR_'.
        """
        if not self.bot_token or not self.chat_id:
            return False

        token_upper = self.bot_token.upper()
        chat_upper = self.chat_id.upper()

        if "YOUR_" in token_upper or "YOUR_" in chat_upper:
            return False

        if "<TOKEN>" in token_upper or "<CHAT_ID>" in chat_upper:
            return False

        return True

    @staticmethod
    def format_price(price: Optional[Union[int, float]]) -> str:
        """
        Formats a numeric price into standard Turkish Lira representation with dot thousands separator.
        Examples:
            62198.0 -> "62.198 TL"
            1500 -> "1.500 TL"
            99.90 -> "99,90 TL"
            0 -> "0 TL"
        """
        if price is None:
            return "0 TL"

        try:
            val = float(price)
        except (ValueError, TypeError):
            return "0 TL"

        # Check if value is essentially an integer
        if round(val, 2).is_integer():
            int_val = int(round(val))
            formatted = f"{int_val:,}".replace(",", ".")
            return f"{formatted} TL"
        else:
            # Format with two decimal places using comma for decimals and dot for thousands
            formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            return f"{formatted} TL"

    def _extract_product_info(self, product: Any) -> Dict[str, Any]:
        """Extracts and normalizes product attributes from a dict or dataclass object."""
        if isinstance(product, dict):
            title = product.get("title", "")
            url = product.get("url", "")
            store = product.get("store", "Vatan Bilgisayar")
            category = product.get("category", "")
            campaign_name = product.get("campaign_name")
            current_price = product.get("current_price") or product.get("normal_price", 0.0)
        else:
            title = getattr(product, "title", "")
            url = getattr(product, "url", "")
            store = getattr(product, "store", "Vatan Bilgisayar")
            category = getattr(product, "category", "")
            campaign_name = getattr(product, "campaign_name", None)
            current_price = getattr(product, "effective_price", getattr(product, "normal_price", 0.0))

        return {
            "title": str(title),
            "url": str(url),
            "store": str(store) if store else "Vatan Bilgisayar",
            "category": str(category) if category else "",
            "campaign_name": campaign_name,
            "current_price": float(current_price) if current_price is not None else 0.0,
        }

    def send_message(
        self,
        text: str,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = False,
        reply_markup: Optional[dict] = None,
    ) -> bool:
        """
        Sends an HTML or Markdown message to the configured Telegram chat.
        Catches connection errors gracefully without raising exceptions.
        """
        if not self.is_configured():
            logger.warning("TelegramNotifier is not configured. Message sending skipped.")
            return False

        endpoint = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        try:
            response = self.session.post(endpoint, json=payload, timeout=30)
            if response.status_code == 200:
                logger.info("Telegram notification sent successfully.")
                return True

            logger.error(
                f"Telegram API returned status {response.status_code}: {response.text}"
            )
            return False
        except requests.RequestException as e:
            logger.error(f"Failed to communicate with Telegram API: {e}")
            return False

    def send_photo(
        self,
        photo_bytes: bytes,
        caption: str = "",
        parse_mode: str = "HTML",
    ) -> bool:
        """
        Sends an image (PNG/JPEG) with optional caption to the configured Telegram chat.
        Catches connection errors gracefully without raising exceptions.
        """
        if not self.is_configured():
            logger.warning("TelegramNotifier is not configured. Photo sending skipped.")
            return False

        endpoint = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        data = {
            "chat_id": self.chat_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        files = {
            "photo": ("chart.png", photo_bytes, "image/png"),
        }

        try:
            response = self.session.post(endpoint, data=data, files=files, timeout=30)
            if response.status_code == 200:
                logger.info("Telegram photo sent successfully.")
                return True

            logger.error(f"Telegram sendPhoto returned status {response.status_code}: {response.text}")
            return False
        except requests.RequestException as e:
            logger.error(f"Failed to communicate with Telegram API (sendPhoto): {e}")
            return False

    @staticmethod
    def get_alert_tier(saving_tl: float, discount_pct: float) -> int:
        """
        Determines the alert severity tier:
        - Tier 3: Extreme Glitch / Fiyat Hatası (>= 35% discount OR (saving >= 25,000 TL and discount >= 30%))
        - Tier 2: Hot Deal / Sıcak Fırsat (>= 20% discount OR (saving >= 7,500 TL and discount >= 15%))
        - Tier 1: Standard Deal / Gece İndirimi (all other qualifying drops, e.g. 5% - 19.9%)
        """
        if discount_pct >= 35.0 or (saving_tl >= 25000.0 and discount_pct >= 30.0):
            return 3
        if discount_pct >= 20.0 or (saving_tl >= 7500.0 and discount_pct >= 15.0):
            return 2
        return 1

    def send_price_drop(
        self,
        product: Union[Dict[str, Any], Any],
        old_price: float,
        new_price: float,
        is_lowest: bool = False,
        fake_analysis: Optional[Dict[str, Any]] = None,
        chart_bytes: Optional[bytes] = None,
    ) -> bool:
        """
        Constructs and sends a rich tiered price drop notification.
        Includes saving TL, discount percentage, campaign badges, and clickable HTML link.
        Front-loads the discount percentage and provides clear visual distinction for price errors.
        """
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)
        url = html.escape(info["url"], quote=True)
        store = html.escape(info["store"], quote=False)

        saving_tl = max(0.0, old_price - new_price)
        discount_pct = ((old_price - new_price) / old_price * 100.0) if old_price > 0 else 0.0

        tier = self.get_alert_tier(saving_tl, discount_pct)

        # Check if this is a known night campaign
        campaign = info.get("campaign_name")
        is_night_campaign = False
        campaign_badge = ""
        if campaign:
            camp_str = str(campaign)
            if "gece" in camp_str.lower() or "🌙" in camp_str:
                is_night_campaign = True
                if not camp_str.startswith("🌙"):
                    camp_str = f"🌙 {camp_str}"
                campaign_badge = f"<b>{html.escape(camp_str, quote=False)}</b>"
            else:
                campaign_badge = f"🎁 <b>{html.escape(camp_str, quote=False)}</b>"

        # 1. Header & Urgency Banner
        if tier == 3:
            header_lines = [
                "🚨🚨🚨 <b>[FİYAT HATASI / GLITCH]</b> 🚨🚨🚨",
                "⚡ <b>SANİYELER İÇİNDE BİTEBİLİR - HEMEN AL!</b>",
            ]
            if discount_pct >= 50.0:
                header_lines.append("⚠️ <b>%50+ DEV İNDİRİM: FİYAT HATASI İHTİMALİ YÜKSEK!</b>")
        elif tier == 2:
            if is_night_campaign:
                header_lines = [
                    f"🔥 <b>GECEYE ÖZEL SICAK FIRSAT! (%{discount_pct:.1f} İndirim)</b>"
                ]
            else:
                header_lines = [
                    f"🔥 <b>SICAK FIRSAT YAKALANDI! (%{discount_pct:.1f} İndirim)</b>"
                ]
        else:
            if is_night_campaign:
                header_lines = [
                    f"🌙 <b>GECEYE ÖZEL İNDİRİM (%{discount_pct:.1f})</b>"
                ]
            else:
                header_lines = [
                    f"📉 <b>FİYAT DÜŞTÜ (%{discount_pct:.1f} İndirim)</b>"
                ]

        if is_lowest:
            if tier == 3:
                header_lines.append("💥 <b>TARİHİ EN DÜŞÜK FİYAT REKORU!</b>")
            elif tier == 2:
                header_lines.append("⭐ <b>Tarihi Dip Fiyat Rekoru!</b>")
            else:
                header_lines.append("⭐ <b>Tarihi En Düşük Fiyat</b>")

        category_str = f" | {html.escape(info['category'], quote=False)}" if info["category"] else ""
        badge_str = f" • {campaign_badge}" if campaign_badge else ""

        # 2. Price formatting & Action button by tier (Vertical "Seçenek 1: Açık ve Net" Layout)
        if tier == 3:
            price_section = (
                f"❌ <b>Eski Fiyat:</b> <s>{self.format_price(old_price)}</s>\n"
                f"💥 <b>YENİ FİYAT:</b> <b>{self.format_price(new_price)}</b> (%{discount_pct:.1f} İndirim)\n"
                f"💰 <b>NAKİT KAZANÇ:</b> <b>{self.format_price(saving_tl)}!</b>"
            )
            button_text = "⚡ KOŞ HEMEN AL / FİYAT HATASI ⚡"
        elif tier == 2:
            price_section = (
                f"❌ <b>Eski Fiyat:</b> <s>{self.format_price(old_price)}</s>\n"
                f"🔥 <b>Yeni Fiyat:</b> <b>{self.format_price(new_price)}</b> (%{discount_pct:.1f} İndirim)\n"
                f"💰 <b>Net Kazanç:</b> <b>{self.format_price(saving_tl)}</b>"
            )
            button_text = "🔥 Fırsatı Yakala / Satın Al"
        else:
            price_section = (
                f"❌ <b>Eski Fiyat:</b> <s>{self.format_price(old_price)}</s>\n"
                f"💳 <b>Yeni Fiyat:</b> <b>{self.format_price(new_price)}</b> (%{discount_pct:.1f} İndirim)\n"
                f"💰 <b>Tasarruf:</b> <b>{self.format_price(saving_tl)}</b>"
            )
            button_text = "🛍️ Ürünü İncele / Satın Al"

        header_str = "\n".join(header_lines)
        product_line = f'📦 <b>(%{discount_pct:.1f})</b> <a href="{url}"><b>{title_escaped}</b></a>'
        store_line = f"🏪 <b>{store}</b>{category_str}{badge_str}"

        # Clean, modern mobile card layout without wrapping divider artifacts
        message = (
            f"{header_str}\n\n"
            f"{product_line}\n"
            f"{store_line}\n\n"
            f"{price_section}"
        )

        if fake_analysis and fake_analysis.get("is_fake"):
            med = self.format_price(fake_analysis.get("median_price"))
            message += f"\n\n⚠️ <b>[ŞÜPHELİ / SUNİ İNDİRİM]:</b> Fiyat son günlerde şişirilip indirilmiş olabilir. Normal piyasa medyanı: <b>{med}</b>"

        reply_markup = {
            "inline_keyboard": [
                [{"text": button_text, "url": info["url"]}]
            ]
        }
        sent = self.send_message(message, parse_mode="HTML", reply_markup=reply_markup)
        if chart_bytes and self.is_configured():
            try:
                self.send_photo(
                    photo_bytes=chart_bytes,
                    caption=f"📈 <b>{title_escaped} Fiyat Değişim Grafiği</b>",
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.debug(f"Otomatik grafik gönderilemedi: {e}")
        return sent

    def send_new_product(self, product: Union[Dict[str, Any], Any]) -> bool:
        """Constructs and sends an alert when a new product is discovered in tracked categories."""
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)
        url = html.escape(info["url"], quote=True)
        store = html.escape(info["store"], quote=False)
        category_str = f" | {html.escape(info['category'], quote=False)}" if info["category"] else ""

        message = (
            "🆕 <b>YENİ ÜRÜN KEŞFEDİLDİ!</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}\n\n"
            f"💳 <b>Fiyat: {self.format_price(info['current_price'])}</b>"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "🔍 Ürünü İncele", "url": info["url"]}]
            ]
        }
        return self.send_message(message, parse_mode="HTML", reply_markup=reply_markup)

    def send_restock(self, product: Union[Dict[str, Any], Any]) -> bool:
        """Constructs and sends an alert when an out-of-stock product returns to stock."""
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)
        url = html.escape(info["url"], quote=True)
        store = html.escape(info["store"], quote=False)
        category_str = f" | {html.escape(info['category'], quote=False)}" if info["category"] else ""

        message = (
            "🔔 <b>STOK GELDİ! (Tekrar Satışta)</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}\n\n"
            f"💳 <b>Fiyat: {self.format_price(info['current_price'])}</b>"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "⚡ Hemen Satın Al", "url": info["url"]}]
            ]
        }
        return self.send_message(message, parse_mode="HTML", reply_markup=reply_markup)

    def send_target_hit(
        self,
        product: Union[Dict[str, Any], Any],
        target_rule: dict
    ) -> bool:
        """Sends an urgent alert when a product matches a user-defined target price threshold."""
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)
        url = html.escape(info["url"], quote=True)
        store = html.escape(info["store"], quote=False)
        category_str = f" | {html.escape(info['category'], quote=False)}" if info["category"] else ""
        price = info["current_price"]
        max_price = float(target_rule.get("max_price", 0.0))
        label = html.escape(str(target_rule.get("label", target_rule.get("keyword", "Avcı Hedefi"))), quote=False)
        saving = max(0.0, max_price - price)
        margin_str = f"\n💰 <b>Fırsat Marjı:</b> Hedefinizden {self.format_price(saving)} daha ucuz!" if saving > 0 else ""

        message = (
            "🎯🎯🎯 <b>[HEDEF FİYAT ALARMI YAKALANDI!]</b> 🎯🎯🎯\n"
            f"⚡ <b>{label.upper()}: BELİRLENEN TAVANIN ALTINDA!</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}\n\n"
            f"🎯 <b>Hedef Tavanınız:</b> {self.format_price(max_price)}\n"
            f"💥 <b>GÜNCEL FİYAT:</b> <b>{self.format_price(price)}</b>"
            f"{margin_str}"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "⚡ KOŞ HEMEN AL / STOK BİTEBİLİR ⚡", "url": info["url"]}]
            ]
        }
        return self.send_message(message, parse_mode="HTML", reply_markup=reply_markup)

    def send_test_message(self) -> bool:
        """Sends a verification message to confirm Telegram bot configuration."""
        message = (
            "🤖 <b>Fiyat Alarm Botu Aktif!</b>\n\n"
            "Telegram bildirim modülü başarıyla bağlandı ve çalışıyor.\n"
            "Tüm fiyat düşüşleri, gece kampanyaları ve stok bildirimleri anlık olarak iletilecektir."
        )
        return self.send_message(message, parse_mode="HTML")

    def send_startup_alert(self, product_count: int, interval_seconds: int) -> bool:
        """Sends an instant confirmation message when the bot starts running."""
        interval_min = interval_seconds // 60 if interval_seconds >= 60 else interval_seconds
        unit_str = f"{interval_min} dakika" if interval_seconds >= 60 else f"{interval_seconds} saniye"
        message = (
            "🟢 <b>FİYAT ALARM BOTU BAŞLATILDI!</b>\n\n"
            f"📊 <b>Takip Edilen:</b> {product_count} Ürün\n"
            f"🏪 <b>Mağazalar:</b> Vatan, MediaMarkt, Amazon, Teknosa\n"
            f"⏱️ <b>Tarama Aralığı:</b> {unit_str}\n"
            "🛡️ <b>Durum:</b> Arka planda aktif olarak çalışıyor."
        )
        return self.send_message(message, parse_mode="HTML")
