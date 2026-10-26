"""
Telegram Notification Module for Fiyat Alarm Botu.
Handles formatted HTML alerts for price drops, night campaigns,
record lowest prices, new product discoveries, and restock alerts.
"""

import html
import logging
import time
from typing import Any, Dict, Optional, Union
import requests

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Sends structured HTML notification messages to a configured Telegram chat."""

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        session: Optional[requests.Session] = None,
        retry_delay: float = 1.0,
    ) -> None:
        self.bot_token = (bot_token or "").strip()
        self.chat_id = str(chat_id or "").strip()
        self.session = session or requests.Session()
        self.retry_delay = retry_delay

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

    def _format_seller_badge(self, store: str, seller: str) -> str:
        """Returns clean formatted HTML badge for retail vs marketplace seller."""
        if not seller:
            return ""
        st_lower = store.lower()
        se_lower = seller.lower()
        if "hepsiburada" in st_lower:
            if se_lower == "hepsiburada":
                return "\n🏪 <b>Satıcı:</b> Hepsiburada (Resmi Satıcı) ✅"
            return f"\n⚠️ <b>Satıcı:</b> {html.escape(seller)} (Pazaryeri Satıcısı)"
        if "amazon" in st_lower:
            if "amazon" in se_lower:
                return "\n🏪 <b>Satıcı:</b> Amazon (Resmi Satıcı) ✅"
            return f"\n⚠️ <b>Satıcı:</b> {html.escape(seller)} (Pazaryeri Satıcısı)"
        return f"\n🏪 <b>Satıcı:</b> {html.escape(seller)}"

    def _extract_product_info(self, product: Any) -> Dict[str, Any]:
        """Extracts and normalizes product attributes from a dict or dataclass object."""
        if isinstance(product, dict):
            title = product.get("title", "")
            url = product.get("url", "")
            store = product.get("store", "Vatan Bilgisayar")
            category = product.get("category", "")
            campaign_name = product.get("campaign_name")
            current_price = product.get("current_price") or product.get("normal_price", 0.0)
            seller = product.get("seller")
            coupon_discount = product.get("coupon_discount")
            coupon_description = product.get("coupon_description")
        else:
            title = getattr(product, "title", "")
            url = getattr(product, "url", "")
            store = getattr(product, "store", "Vatan Bilgisayar")
            category = getattr(product, "category", "")
            campaign_name = getattr(product, "campaign_name", None)
            current_price = getattr(product, "effective_price", getattr(product, "normal_price", 0.0))
            seller = getattr(product, "seller", None)
            coupon_discount = getattr(product, "coupon_discount", None)
            coupon_description = getattr(product, "coupon_description", None)

        return {
            "title": str(title),
            "url": str(url),
            "store": str(store) if store else "Vatan Bilgisayar",
            "category": str(category) if category else "",
            "campaign_name": campaign_name,
            "current_price": float(current_price) if current_price is not None else 0.0,
            "seller": str(seller).strip() if seller else "",
            "coupon_discount": float(coupon_discount) if coupon_discount else 0.0,
            "coupon_description": str(coupon_description).strip() if coupon_description else "",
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
        safe_text = text
        if safe_text and len(safe_text) > 4000:
            safe_text = safe_text[:3920] + "\n\n<i>...(mesaj sınırı nedeniyle kısaltıldı)</i>"

        payload = {
            "chat_id": self.chat_id,
            "text": safe_text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                response = self.session.post(endpoint, json=payload, timeout=25)
                if response.status_code == 200:
                    logger.info("Telegram notification sent successfully.")
                    return True

                logger.error(
                    f"Telegram API returned status {response.status_code}: {response.text}"
                )
                return False
            except (requests.RequestException, ConnectionResetError, OSError) as e:
                if attempt < max_retries:
                    logger.warning(
                        f"Telegram API bağlantı hatası ({e}). {attempt}/{max_retries} deneme. Yeniden deneniyor..."
                    )
                    time.sleep(self.retry_delay * attempt)
                    try:
                        self.session.close()
                    except Exception:
                        pass
                else:
                    logger.error(f"Failed to communicate with Telegram API: {e}")
                    return False
        return False

    def send_photo(
        self,
        photo_bytes: Optional[bytes] = None,
        photo: Any = None,
        caption: str = "",
        parse_mode: str = "HTML",
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Sends an image (PNG/JPEG) with optional caption and inline keyboard to Telegram.
        Supports photo_bytes or photo (bytes, file-like, or URL string).
        """
        if not self.is_configured():
            logger.warning("TelegramNotifier is not configured. Photo sending skipped.")
            return False

        endpoint = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        data: Dict[str, Any] = {
            "chat_id": self.chat_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        if reply_markup:
            import json
            data["reply_markup"] = json.dumps(reply_markup)

        img_bytes = photo_bytes
        if img_bytes is None and isinstance(photo, (bytes, bytearray)):
            img_bytes = bytes(photo)

        files = None
        if img_bytes:
            files = {"photo": ("chart.png", img_bytes, "image/png")}
        elif isinstance(photo, str) and (photo.startswith("http://") or photo.startswith("https://")):
            data["photo"] = photo
        elif hasattr(photo, "read"):
            files = {"photo": ("chart.png", photo, "image/png")}

        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                response = self.session.post(endpoint, data=data, files=files, timeout=30)
                if response.status_code == 200:
                    logger.info("Telegram photo sent successfully.")
                    return True
                logger.error(f"Telegram sendPhoto returned status {response.status_code}: {response.text}")
                return False
            except (requests.RequestException, ConnectionResetError, OSError) as e:
                if attempt < max_retries:
                    logger.warning(f"Telegram photo bağlantı hatası ({e}). {attempt}/{max_retries} deneme. Yeniden deneniyor...")
                    time.sleep(self.retry_delay * attempt)
                    try:
                        self.session.close()
                    except Exception:
                        pass
                else:
                    logger.error(f"Failed to communicate with Telegram API (sendPhoto): {e}")
                    return False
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

    def format_price_drop_message(
        self,
        product: Union[Dict[str, Any], Any],
        old_price: float,
        new_price: float,
        is_lowest: bool = False,
        fake_analysis: Optional[Dict[str, Any]] = None,
        is_glitch: bool = False,
        is_all_time_low: bool = False,
        cross_store_matches: Optional[List[Dict[str, Any]]] = None,
        is_vip: bool = False,
    ) -> str:
        """Formats rich HTML text for price drop alerts including glitch and cross-store badges."""
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)
        url = html.escape(info["url"], quote=True)
        store = html.escape(info["store"], quote=False)

        saving_tl = max(0.0, old_price - new_price)
        discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0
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

        header_lines: List[str] = []
        if is_glitch:
            header_lines.append("🚨 <b>[OLASI FİYAT HATASI / ACİL KUPON İHTİMALİ]</b>")
            header_lines.append("⚡ <b>YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ</b>")
        elif tier == 3:
            header_lines.append("🚨 <b>[FİYAT HATASI / GLITCH]</b>")
            header_lines.append("⚡ <b>YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ</b>")
        elif tier == 2:
            if is_night_campaign:
                header_lines.append(f"🔥 <b>GECEYE ÖZEL SICAK FIRSAT! (%{discount_pct:.1f})</b>")
            else:
                header_lines.append(f"🔥 <b>SICAK FIRSAT (%{discount_pct:.1f})</b>")

        if is_vip:
            header_lines.insert(0, "🎯 <b>[ÖNCELİKLİ TAKİP / VIP ÜRÜN]</b>")

        if is_all_time_low:
            header_lines.append("🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>")

        category_str = f" | {html.escape(info['category'], quote=False)}" if info["category"] else ""
        badge_str = f" • {campaign_badge}" if campaign_badge else ""

        price_section = (
            f"❌ <b>Eski:</b> <s>{self.format_price(old_price)}</s>\n"
            f"🔥 <b>Yeni:</b> <b>{self.format_price(new_price)}</b> (-{self.format_price(saving_tl)}, %{discount_pct:.1f})"
        )

        if info.get("coupon_discount") and info["coupon_discount"] > 0:
            c_val = info["coupon_discount"]
            c_desc = info.get("coupon_description") or "Kupon İndirimi"
            price_section += (
                f"\n🎟️ <b>KUPON:</b> -{self.format_price(c_val)} ({html.escape(c_desc)})"
            )

        header_prefix = ("\n".join(header_lines) + "\n\n") if header_lines else ""
        product_line = f'📦 <b>(%{discount_pct:.1f})</b> <a href="{url}"><b>{title_escaped}</b></a>'

        seller = info.get("seller") or ""
        seller_line = ""
        if seller:
            st_lower = store.lower()
            se_lower = seller.lower()
            if "hepsiburada" in st_lower:
                if se_lower == "hepsiburada":
                    seller_line = "\n🏪 <b>Satıcı:</b> Hepsiburada (Resmi Satıcı) ✅"
                else:
                    seller_line = f"\n⚠️ <b>Satıcı:</b> {html.escape(seller)} (Pazaryeri Satıcısı)"
            elif "amazon" in st_lower:
                if "amazon" in se_lower:
                    seller_line = "\n🏪 <b>Satıcı:</b> Amazon (Resmi Satıcı) ✅"
                else:
                    seller_line = f"\n⚠️ <b>Satıcı:</b> {html.escape(seller)} (Pazaryeri Satıcısı)"
            else:
                seller_line = f"\n🏪 <b>Satıcı:</b> {html.escape(seller)}"

        store_line = f"🏪 <b>{store}</b>{category_str}{badge_str}{seller_line}"

        message = (
            f"{header_prefix}"
            f"{product_line}\n"
            f"{store_line}\n\n"
            f"{price_section}"
        )

        if fake_analysis and fake_analysis.get("compact_badge"):
            message += f"\n\n{fake_analysis['compact_badge']}"
        elif fake_analysis and fake_analysis.get("is_fake"):
            med = self.format_price(fake_analysis.get("median_price"))
            message += f"\n\n⚠️ <b>SAHTE İNDİRİM:</b> Normalden pahalı | Piyasa medyanı: <b>{med}</b>"

        if cross_store_matches:
            # Filter out crazy dropshipper/marketplace outliers (e.g. >1.35x of baseline price)
            bench = old_price if old_price > 0 else new_price
            valid_matches = [
                m for m in cross_store_matches
                if isinstance(m, dict) and "price" in m and (bench <= 0 or m["price"] <= bench * 1.35)
            ]
            if valid_matches:
                market_parts = [f"{m['store']}: {self.format_price(m['price'])}" for m in valid_matches]
                message += f"\n\n💡 <b>Piyasa:</b> " + " | ".join(market_parts)

        return message

    def send_price_drop(
        self,
        product: Union[Dict[str, Any], Any],
        old_price: float,
        new_price: float,
        is_lowest: bool = False,
        fake_analysis: Optional[Dict[str, Any]] = None,
        chart_bytes: Optional[bytes] = None,
        is_vip: bool = False,
        is_glitch: bool = False,
        is_all_time_low: bool = False,
        cross_store_matches: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Constructs and sends a rich tiered price drop notification.
        Includes saving TL, discount percentage, campaign badges, and clickable HTML link.
        Front-loads the discount percentage and provides clear visual distinction for price errors.
        """
        info = self._extract_product_info(product)
        title_escaped = html.escape(info["title"], quote=False)

        if new_price <= 0:
            logger.warning(f"send_price_drop iptal edildi: new_price <= 0 ({new_price} TL). Bildirim gönderilmeyecek.")
            return False

        message = self.format_price_drop_message(
            product=product,
            old_price=old_price,
            new_price=new_price,
            is_lowest=is_lowest,
            fake_analysis=fake_analysis,
            is_glitch=is_glitch,
            is_all_time_low=is_all_time_low,
            cross_store_matches=cross_store_matches,
            is_vip=is_vip,
        )

        saving_tl = max(0.0, old_price - new_price)
        discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0
        tier = self.get_alert_tier(saving_tl, discount_pct)

        button_text = "🛒 Ürüne Git"

        product_id = info.get("id") or (product.get("id") if isinstance(product, dict) else getattr(product, "id", None))
        if product_id:
            reply_markup = self.create_deal_keyboard(
                product_url=info["url"],
                product_id=product_id,
                button_text=button_text,
            )
        else:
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
        seller_badge = self._format_seller_badge(info["store"], info.get("seller", ""))

        message = (
            "🆕 <b>YENİ ÜRÜN KEŞFEDİLDİ!</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}{seller_badge}\n\n"
            f"💳 <b>Fiyat: {self.format_price(info['current_price'])}</b>"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "🛒 Ürüne Git", "url": info["url"]}]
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
        seller_badge = self._format_seller_badge(info["store"], info.get("seller", ""))

        message = (
            "🔔 <b>STOK GELDİ! (Tekrar Satışta)</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}{seller_badge}\n\n"
            f"💳 <b>Fiyat: {self.format_price(info['current_price'])}</b>"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "🛒 Ürüne Git", "url": info["url"]}]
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
        seller_badge = self._format_seller_badge(info["store"], info.get("seller", ""))
        price = info["current_price"]
        max_price = float(target_rule.get("max_price", 0.0))
        label = html.escape(str(target_rule.get("label", target_rule.get("keyword", "Avcı Hedefi"))), quote=False)
        saving = max(0.0, max_price - price)
        margin_str = f"\n💰 <b>Fırsat Marjı:</b> Hedefinizden {self.format_price(saving)} daha ucuz!" if saving > 0 else ""

        message = (
            "🎯🎯🎯 <b>[HEDEF FİYAT ALARMI YAKALANDI!]</b> 🎯🎯🎯\n"
            f"⚡ <b>{label.upper()}: BELİRLENEN TAVANIN ALTINDA!</b>\n\n"
            f'📦 <a href="{url}"><b>{title_escaped}</b></a>\n'
            f"🏪 <b>{store}</b>{category_str}{seller_badge}\n\n"
            f"🎯 <b>Hedef Tavanınız:</b> {self.format_price(max_price)}\n"
            f"💥 <b>GÜNCEL FİYAT:</b> <b>{self.format_price(price)}</b>"
            f"{margin_str}"
        )

        reply_markup = {
            "inline_keyboard": [
                [{"text": "🛒 Ürüne Git", "url": info["url"]}]
            ]
        }
        return self.send_message(message, parse_mode="HTML", reply_markup=reply_markup)


    def create_deal_keyboard(
        self,
        product_url: str,
        product_id: Optional[int] = None,
        button_text: str = "🛒 Ürüne Git",
    ) -> Dict[str, Any]:
        """Constructs an interactive Telegram inline keyboard for deal notifications."""
        keyboard = []
        if product_id is not None:
            # Row 1: Mute and Chart
            keyboard.append([
                {"text": "🔕 Bu Ürünü Sustur", "callback_data": f"mute:{product_id}"},
                {"text": "📊 Fiyat Grafiği", "callback_data": f"chart:{product_id}"},
            ])
            # Row 2: Store link (Ürünü İncele / Satın Al)
            keyboard.append([
                {"text": button_text, "url": product_url}
            ])
        else:
            keyboard.append([
                {"text": button_text, "url": product_url}
            ])

        return {"inline_keyboard": keyboard}

    def send_test_message(self) -> bool:
        """Sends a verification message to confirm Telegram bot configuration."""
        message = (
            "🤖 <b>Fiyat Alarm Botu Aktif!</b>\n\n"
            "Telegram bildirim modülü başarıyla bağlandı ve çalışıyor.\n"
            "Tüm fiyat düşüşleri, gece kampanyaları ve stok bildirimleri anlık olarak iletilecektir."
        )
        return self.send_message(message, parse_mode="HTML")

    def send_startup_alert(
        self,
        product_count: int,
        interval_seconds: int,
        stores: Optional[List[str]] = None,
    ) -> bool:
        """Sends an instant confirmation message when the bot starts running."""
        interval_min = interval_seconds // 60 if interval_seconds >= 60 else interval_seconds
        unit_str = f"{interval_min} dakika" if interval_seconds >= 60 else f"{interval_seconds} saniye"
        if not stores:
            stores = ["Vatan Bilgisayar", "MediaMarkt", "Amazon", "Teknosa", "İncehesap", "İtopya", "Hepsiburada"]
        stores_str = ", ".join(stores)
        message = (
            "🟢 <b>FİYAT ALARM BOTU BAŞLATILDI!</b>\n\n"
            f"📊 <b>Takip Edilen:</b> {product_count:,} Ürün\n"
            f"🏪 <b>Mağazalar ({len(stores)}):</b> {stores_str}\n"
            f"⏱️ <b>Tarama Aralığı:</b> {unit_str}\n"
            "🛡️ <b>Durum:</b> Arka planda aktif olarak çalışıyor."
        )
        return self.send_message(message, parse_mode="HTML")

    def send_catalog_update(
        self,
        new_count: int,
        total_count: int,
        stores: List[str],
        category_breakdown: Optional[Dict[str, int]] = None,
    ) -> bool:
        """Sends an informative Telegram update when new products/stores are added to the catalog."""
        stores_str = ", ".join(stores)
        breakdown_str = ""
        if category_breakdown:
            items = [f"  • {cat}: {count} ürün" for cat, count in category_breakdown.items() if count > 0]
            if items:
                breakdown_str = "\n" + "\n".join(items)

        message = (
            "🔄 <b>KATALOG GÜNCELLENDİ / YENİ ÜRÜNLER EKLENDİ</b>\n\n"
            f"➕ <b>Yeni Eklenen:</b> +{new_count:,} Ürün\n"
            f"📊 <b>Toplam Takip Edilen:</b> {total_count:,} Ürün\n"
            f"🏪 <b>Aktif Mağazalar ({len(stores)}):</b> {stores_str}\n"
        )
        if breakdown_str:
            message += f"📂 <b>Kategori Dağılımı:</b>{breakdown_str}\n"
        message += "\n🛡️ <i>Tüm yeni ürünlerin taban fiyatları kaydedildi, anlık indirim takibi devrede.</i>"
        return self.send_message(message, parse_mode="HTML")
