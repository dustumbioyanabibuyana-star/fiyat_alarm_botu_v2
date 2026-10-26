"""
Unit tests for Telegram Notifier Module (notifier.py).
Tests message formatting, HTML parsing, price drop calculations,
campaign badges, restock alerts, test messages, and error handling.
"""

from unittest.mock import MagicMock, patch
import pytest
import requests

from fiyat_alarm_botu.notifier import TelegramNotifier
from fiyat_alarm_botu.scrapers.base import ParsedProduct


@pytest.fixture
def mock_session():
    """Provides a mocked requests.Session."""
    session = MagicMock(spec=requests.Session)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 123}}
    mock_resp.text = '{"ok": true}'
    session.post.return_value = mock_resp
    return session


@pytest.fixture
def notifier(mock_session):
    """Provides a configured TelegramNotifier instance with mocked session."""
    return TelegramNotifier(
        bot_token="123456789:ABCdefGHIjklMNOpqrsTUVwxyz",
        chat_id="987654321",
        session=mock_session,
        retry_delay=0.0,
    )


@pytest.fixture
def sample_product():
    """Provides a sample product dictionary."""
    return {
        "title": "AMD Ryzen 7 7800X3D 4.2GHz 96MB 120W AM5 Tray İşlemci",
        "url": "https://www.vatanbilgisayar.com/amd-ryzen-7-7800x-3d.html",
        "store": "Vatan Bilgisayar",
        "category": "İşlemci",
        "current_price": 14500.0,
        "normal_price": 16000.0,
        "campaign_price": 14500.0,
        "campaign_name": None,
        "is_in_stock": 1,
    }


class TestConfiguration:
    """Tests for TelegramNotifier configuration validation."""

    def test_is_configured_valid(self, notifier):
        assert notifier.is_configured() is True

    @pytest.mark.parametrize("token,chat_id", [
        ("", "12345"),
        ("12345", ""),
        (None, "12345"),
        ("12345", None),
        ("   ", "12345"),
        ("YOUR_BOT_TOKEN", "12345"),
        ("12345", "YOUR_CHAT_ID"),
        ("YOUR_TELEGRAM_BOT_TOKEN", "YOUR_TELEGRAM_CHAT_ID"),
    ])
    def test_is_configured_invalid(self, token, chat_id):
        notifier = TelegramNotifier(bot_token=token, chat_id=chat_id)
        assert notifier.is_configured() is False


class TestFormatPrice:
    """Tests for Turkish Lira currency formatting."""

    def test_format_price_integer_values(self):
        assert TelegramNotifier.format_price(62198.0) == "62.198 TL"
        assert TelegramNotifier.format_price(1500) == "1.500 TL"
        assert TelegramNotifier.format_price(50) == "50 TL"
        assert TelegramNotifier.format_price(1000000.0) == "1.000.000 TL"

    def test_format_price_decimal_values(self):
        assert TelegramNotifier.format_price(99.90) == "99,90 TL"
        assert TelegramNotifier.format_price(1234.5) == "1.234,50 TL"

    def test_format_price_edge_cases(self):
        assert TelegramNotifier.format_price(0) == "0 TL"
        assert TelegramNotifier.format_price(None) == "0 TL"


class TestSendMessage:
    """Tests for send_message HTTP call behavior and error handling."""

    def test_send_message_success(self, notifier, mock_session):
        success = notifier.send_message("<b>Test Message</b>")
        assert success is True

        mock_session.post.assert_called_once()
        call_args = mock_session.post.call_args
        assert call_args[0][0] == f"https://api.telegram.org/bot{notifier.bot_token}/sendMessage"
        payload = call_args[1]["json"]
        assert payload["chat_id"] == "987654321"
        assert payload["text"] == "<b>Test Message</b>"
        assert payload["parse_mode"] == "HTML"
        assert payload["disable_web_page_preview"] is False

    def test_send_message_unconfigured_skips_post(self, mock_session):
        unconfigured = TelegramNotifier(bot_token="", chat_id="", session=mock_session)
        success = unconfigured.send_message("Hello")
        assert success is False
        mock_session.post.assert_not_called()

    def test_send_message_http_error(self, notifier, mock_session):
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = '{"ok": false, "description": "Bad Request: chat not found"}'
        mock_session.post.return_value = mock_resp

        success = notifier.send_message("Hello")
        assert success is False

    def test_send_message_request_exception(self, notifier, mock_session):
        mock_session.post.side_effect = requests.RequestException("Connection timeout")
        success = notifier.send_message("Hello")
        assert success is False


class TestSendPriceDrop:
    """Tests for price drop alerts, calculations, badges, and clickable links."""

    def test_send_price_drop_normal(self, notifier, mock_session, sample_product):
        old_price = 10000.0
        new_price = 8000.0  # 2.000 TL drop, 20% discount

        success = notifier.send_price_drop(sample_product, old_price=old_price, new_price=new_price)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]

        # Checks
        assert sample_product["title"] in text
        assert f'<a href="{sample_product["url"]}">' in text
        assert "10.000 TL" in text  # Old price
        assert "8.000 TL" in text   # New price
        assert "2.000 TL" in text   # Saving amount
        assert "%20" in text or "20%" in text or "20.0" in text  # Discount %
        assert "FİYAT DÜŞTÜ" not in text

    def test_send_price_drop_with_night_campaign(self, notifier, mock_session, sample_product):
        sample_product["campaign_name"] = "🌙 Gece'ye özel Sepette İndirim!"
        success = notifier.send_price_drop(
            sample_product,
            old_price=20000.0,
            new_price=17000.0,
            is_lowest=False
        )
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "🌙" in text
        assert "Gece" in text

    def test_send_price_drop_record_lowest(self, notifier, mock_session, sample_product):
        success = notifier.send_price_drop(
            sample_product,
            old_price=15000.0,
            new_price=12000.0,
            is_lowest=True
        )
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        # "Tarihi En Düşük Fiyat" phrases removed per user request
        assert "TARİHİ EN DÜŞÜK" not in text.upper()
        assert "DİP FİYAT" not in text.upper()

    def test_send_price_drop_with_parsed_product_object(self, notifier, mock_session):
        parsed = ParsedProduct(
            url="https://www.vatanbilgisayar.com/test-gpu.html",
            title="MSI RTX 5070 Ti 16GB",
            normal_price=45000.0,
            campaign_price=39999.0,
            campaign_name="Sepette %10 İndirim"
        )
        success = notifier.send_price_drop(parsed, old_price=45000.0, new_price=39999.0)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "MSI RTX 5070 Ti 16GB" in text
        assert "https://www.vatanbilgisayar.com/test-gpu.html" in text

    def test_send_price_drop_tier1_standard(self, notifier, mock_session, sample_product):
        # 10,000 -> 9,200 (800 TL drop, 8% -> Tier 1)
        success = notifier.send_price_drop(sample_product, old_price=10000.0, new_price=9200.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]
        # "FİYAT DÜŞTÜ" header removed per user request
        assert "FİYAT DÜŞTÜ" not in text
        assert "(%8.0)" in text
        assert "9.200 TL" in text
        assert "10.000 TL" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

    def test_send_price_drop_tier2_hot_deal(self, notifier, mock_session, sample_product):
        # 20,000 -> 16,000 (4,000 TL drop, 20% -> Tier 2)
        success = notifier.send_price_drop(sample_product, old_price=20000.0, new_price=16000.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]
        assert "SICAK FIRSAT" in text
        assert "(%20.0)" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

    def test_send_price_drop_tier3_critical_glitch(self, notifier, mock_session, sample_product):
        # 80,000 -> 44,000 (36,000 TL drop, 45% -> Genuine Tier 3 Glitch)
        success = notifier.send_price_drop(sample_product, old_price=80000.0, new_price=44000.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]
        assert "FİYAT HATASI" in text
        assert "YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

    def test_night_campaign_does_not_trigger_false_glitch_alert(self, notifier, mock_session, sample_product):
        # User case: 86,999 -> 78,299 (8,700 TL drop, 10% with night campaign)
        sample_product["campaign_name"] = "🌙 Gece'ye özel Sepette"
        success = notifier.send_price_drop(sample_product, old_price=86999.0, new_price=78299.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]
        assert "FİYAT HATASI" not in text
        assert "🌙" in text
        assert "Gece'ye özel Sepette" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

    def test_night_campaign_tier2_hot_deal(self, notifier, mock_session, sample_product):
        # User case: 82,489 -> 70,115 (12,374 TL drop, 15% with night campaign)
        sample_product["campaign_name"] = "🌙 Gece'ye özel Sepette"
        success = notifier.send_price_drop(sample_product, old_price=82489.0, new_price=70115.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]
        assert "FİYAT HATASI" not in text
        assert "SICAK FIRSAT" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

    def test_send_price_drop_vip_priority_badge(self, notifier, mock_session, sample_product):
        sample_product["title"] = "AMD Ryzen 7 7800X3D Soket AM5 İşlemci"
        success = notifier.send_price_drop(sample_product, old_price=16000.0, new_price=15850.0, is_vip=True)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "🎯 <b>[ÖNCELİKLİ TAKİP / VIP ÜRÜN]</b>" in text
        assert "AMD Ryzen 7 7800X3D" in text


class TestSendNewProduct:
    """Tests for new product discovery alerts."""

    def test_send_new_product(self, notifier, mock_session, sample_product):
        success = notifier.send_new_product(sample_product)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]

        assert sample_product["title"] in text
        assert f'<a href="{sample_product["url"]}">' in text
        assert "YENİ ÜRÜN" in text.upper() or "YENİ" in text.upper()
        assert notifier.format_price(sample_product["current_price"]) in text


class TestSendRestock:
    """Tests for back-in-stock alerts."""

    def test_send_restock(self, notifier, mock_session, sample_product):
        success = notifier.send_restock(sample_product)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]

        assert sample_product["title"] in text
        assert f'<a href="{sample_product["url"]}">' in text
        assert "STOK" in text.upper()
        assert notifier.format_price(sample_product["current_price"]) in text


class TestSendTestMessage:
    """Tests for bot connection verification message."""

    def test_send_test_message(self, notifier, mock_session):
        success = notifier.send_test_message()
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "Fiyat Alarm Botu" in text
        assert "başarıyla" in text or "aktif" in text.lower()

    def test_send_startup_alert(self, notifier, mock_session):
        success = notifier.send_startup_alert(product_count=630, interval_seconds=180)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        assert "FİYAT ALARM BOTU BAŞLATILDI" in text
        assert "630 Ürün" in text
        assert "3 dakika" in text
        assert "İtopya" in text


class TestSendTargetHit:
    """Tests for user-defined target / sniping threshold alerts."""

    def test_send_target_hit(self, notifier, mock_session, sample_product):
        rule = {"keyword": "7800x3d", "max_price": 15000.0, "label": "Ryzen 7800X3D Avı"}
        success = notifier.send_target_hit(sample_product, rule)
        assert success is True

        payload = mock_session.post.call_args[1]["json"]
        text = payload["text"]
        markup = payload["reply_markup"]

        assert "HEDEF FİYAT ALARMI" in text
        assert "RYZEN 7800X3D AVI" in text
        assert "15.000 TL" in text
        assert "14.500 TL" in text
        assert "Ürüne Git" in markup["inline_keyboard"][0][0]["text"]

