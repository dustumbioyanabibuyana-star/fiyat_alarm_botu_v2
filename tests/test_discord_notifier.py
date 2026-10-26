"""
Unit tests for DiscordNotifier module.
Tests Embed payload formatting, price drops, glitches, restocks, and HTTP POST behavior.
"""

from unittest.mock import MagicMock, patch
import pytest

from discord_notifier import DiscordNotifier


@pytest.fixture
def mock_session():
    session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 204
    session.post.return_value = mock_resp
    return session


@pytest.fixture
def configured_notifier(mock_session):
    return DiscordNotifier(
        webhook_url="https://discord.com/api/webhooks/123456/abcdef",
        enabled=True,
        session=mock_session,
    )


@pytest.fixture
def disabled_notifier(mock_session):
    return DiscordNotifier(
        webhook_url="",
        enabled=False,
        session=mock_session,
    )


class TestDiscordNotifierConfig:
    def test_is_configured(self, configured_notifier, disabled_notifier):
        assert configured_notifier.is_configured() is True
        assert disabled_notifier.is_configured() is False

        # Disabled even with URL
        n2 = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/123", enabled=False)
        assert n2.is_configured() is False


class TestDiscordPriceDrop:
    def test_send_price_drop_normal(self, configured_notifier, mock_session):
        product = {
            "title": "AMD Ryzen 7 7800X3D İşlemci",
            "url": "https://vatanbilgisayar.com/7800x3d.html",
            "store": "Vatan Bilgisayar",
            "category": "İşlemci",
        }
        success = configured_notifier.send_price_drop(
            product=product,
            old_price=16000.0,
            new_price=13500.0,
        )
        assert success is True
        assert mock_session.post.called

        payload = mock_session.post.call_args[1]["json"]
        assert "embeds" in payload
        embed = payload["embeds"][0]
        assert "7800X3D" in embed["title"]
        assert embed["url"] == product["url"]

        field_names = [f["name"] for f in embed["fields"]]
        assert "Eski Fiyat" in field_names
        assert "Yeni Fiyat" in field_names
        assert "Kazanç" in field_names

    def test_send_price_drop_glitch_alert(self, configured_notifier, mock_session):
        product = {
            "title": "ASUS RTX 5080 16GB",
            "url": "https://gaming.gen.tr/rtx-5080",
            "store": "Gaming.gen.tr",
        }
        success = configured_notifier.send_price_drop(
            product=product,
            old_price=80000.0,
            new_price=35000.0,
            is_glitch=True,
            is_all_time_low=True,
            cross_store_matches=[{"store": "İncehesap", "price": 79000.0}],
        )
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        embed = payload["embeds"][0]
        assert "FİYAT HATASI" in embed["title"]
        assert embed["color"] == 0xE74C3C  # Red for glitch
        field_dict = {f["name"]: f["value"] for f in embed["fields"]}
        assert "Piyasa Kıyaslama" in field_dict
        assert "İncehesap" in field_dict["Piyasa Kıyaslama"]

    def test_disabled_notifier_does_not_send_request(self, disabled_notifier, mock_session):
        product = {"title": "Test", "url": "https://example.com", "store": "Store"}
        success = disabled_notifier.send_price_drop(product, 1000.0, 800.0)
        assert success is False
        assert not mock_session.post.called


class TestDiscordRestockAndTarget:
    def test_send_restock(self, configured_notifier, mock_session):
        product = {
            "title": "DualSense Controller",
            "url": "https://vatanbilgisayar.com/dualsense",
            "store": "Vatan",
            "current_price": 3200.0,
        }
        success = configured_notifier.send_restock(product)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        embed = payload["embeds"][0]
        assert "STOKTA" in embed["title"]

    def test_send_target_alert(self, configured_notifier, mock_session):
        product = {
            "title": "PlayStation 5 Pro",
            "url": "https://vatanbilgisayar.com/ps5-pro",
            "store": "Vatan",
        }
        success = configured_notifier.send_target_alert(product, target_price=45000.0, current_price=44000.0)
        assert success is True
        payload = mock_session.post.call_args[1]["json"]
        embed = payload["embeds"][0]
        assert "HEDEF FİYAT" in embed["title"]
