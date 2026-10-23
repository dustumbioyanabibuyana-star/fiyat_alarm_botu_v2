"""
Unit tests for Two-Way Interactive Telegram Bot Service (Phase 2).
Tests command handling, authorization, target management, search, and polling loop.
"""

from unittest.mock import MagicMock, patch
import pytest

from database import Database
from notifier import TelegramNotifier
from telegram_bot import TelegramBotService


@pytest.fixture
def temp_tg_db(tmp_path):
    db_file = str(tmp_path / "tg_test.db")
    db = Database(db_file)
    db.init_db()
    return db


@pytest.fixture
def mock_notifier():
    notifier = MagicMock(spec=TelegramNotifier)
    notifier.session = MagicMock()
    notifier.bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    notifier.chat_id = "12345678"
    notifier.is_configured.return_value = True
    notifier.format_price.side_effect = lambda p: f"{int(p):,} TL".replace(",", ".") if p else "0 TL"
    notifier.send_message.return_value = True
    return notifier


@pytest.fixture
def bot_service(temp_tg_db, mock_notifier):
    return TelegramBotService(notifier=mock_notifier, db=temp_tg_db)


def test_unauthorized_user_blocked(bot_service, mock_notifier):
    """Verifies that messages from unauthorized chat IDs are rejected."""
    reply = bot_service.handle_message(chat_id="99999999", text="/durum")
    assert "Yetkisiz" in reply
    # No action executed
    assert len(bot_service.db.get_all_products()) == 0


def test_cmd_start_and_yardim(bot_service):
    """Verifies that /start and /yardim return the command catalog."""
    reply_start = bot_service.handle_message(chat_id="12345678", text="/start")
    assert "/durum" in reply_start
    assert "/ekle" in reply_start
    assert "/sil" in reply_start
    assert "/liste" in reply_start

    reply_help = bot_service.handle_message(chat_id="12345678", text="/yardim")
    assert "/durum" in reply_help


def test_cmd_durum(bot_service, temp_tg_db):
    """Verifies that /durum reports accurate bot metrics and database count."""
    temp_tg_db.upsert_product(
        url="https://www.vatanbilgisayar.com/item1.html",
        title="Test Monitor",
        store="Vatan",
        normal_price=5000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    reply = bot_service.handle_message(chat_id="12345678", text="/durum")
    assert "Aktif" in reply or "AKTİF" in reply
    assert "1" in reply  # 1 product


def test_cmd_liste(bot_service, temp_tg_db):
    """Verifies that /liste lists tracked products with price info."""
    temp_tg_db.upsert_product(
        url="https://www.vatanbilgisayar.com/gpu1.html",
        title="MSI RTX 5080 Ventus",
        store="Vatan",
        normal_price=60000.0,
        campaign_price=58000.0,
        campaign_name=None,
        is_in_stock=True,
    )
    reply = bot_service.handle_message(chat_id="12345678", text="/liste")
    assert "MSI RTX 5080 Ventus" in reply
    assert "58.000 TL" in reply or "58000" in reply


def test_cmd_ara(bot_service, temp_tg_db):
    """Verifies product search by keyword."""
    temp_tg_db.upsert_product(
        url="https://www.vatanbilgisayar.com/7800x3d.html",
        title="AMD Ryzen 7 7800X3D İşlemci",
        store="Vatan",
        normal_price=16000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    # Match
    reply = bot_service.handle_message(chat_id="12345678", text="/ara 7800X3D")
    assert "AMD Ryzen 7 7800X3D" in reply

    # No match
    reply_none = bot_service.handle_message(chat_id="12345678", text="/ara BilinmeyenParca")
    assert "bulunamadı" in reply_none.lower() or "kayıt yok" in reply_none.lower()


def test_cmd_ekle_product_valid(bot_service, temp_tg_db):
    """Verifies adding a valid product URL with optional target price."""
    url = "https://www.vatanbilgisayar.com/yeni-parca.html"
    reply = bot_service.handle_message(chat_id="12345678", text=f"/ekle {url} 25000")
    assert "eklendi" in reply.lower() or "başarıyla" in reply.lower()

    # Check database
    custom = temp_tg_db.get_custom_targets()
    assert len(custom) == 1
    assert custom[0]["url"] == url
    assert custom[0]["target_price"] == 25000.0


def test_cmd_ekle_invalid_url(bot_service):
    """Verifies rejection of unsupported store URLs."""
    reply = bot_service.handle_message(chat_id="12345678", text="/ekle https://www.trendyol.com/urun-123")
    assert "desteklenmeyen" in reply.lower() or "geçersiz" in reply.lower()


def test_cmd_sil(bot_service, temp_tg_db):
    """Verifies deleting a product by ID or URL."""
    prod, _, _ = temp_tg_db.upsert_product(
        url="https://www.vatanbilgisayar.com/silinecek.html",
        title="Silinecek Parça",
        store="Vatan",
        normal_price=3000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    # Delete by ID
    reply = bot_service.handle_message(chat_id="12345678", text=f"/sil {prod['id']}")
    assert "silindi" in reply.lower()
    assert temp_tg_db.get_product_by_url(prod["url"]) is None

    # Delete non-existent
    reply_fail = bot_service.handle_message(chat_id="12345678", text="/sil 99999")
    assert "bulunamadı" in reply_fail.lower()


def test_cmd_alarm_and_alarmlar(bot_service):
    """Verifies adding and listing target sniper alarms."""
    reply_add = bot_service.handle_message(chat_id="12345678", text="/alarm 5070 35000")
    assert "alarm" in reply_add.lower() or "başarıyla" in reply_add.lower()

    reply_list = bot_service.handle_message(chat_id="12345678", text="/alarmlar")
    assert "5070" in reply_list
    assert "35.000 TL" in reply_list or "35000" in reply_list


def test_poll_updates_once(bot_service, mock_notifier):
    """Verifies fetching updates from Telegram API and dispatching replies."""
    fake_updates_response = {
        "ok": True,
        "result": [
            {
                "update_id": 101,
                "message": {
                    "chat": {"id": 12345678},
                    "text": "/durum",
                },
            }
        ],
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = fake_updates_response

    with patch.object(mock_notifier.session, "get", return_value=mock_resp):
        next_offset = bot_service.poll_updates_once(offset=100)
        assert next_offset == 102
        mock_notifier.send_message.assert_called_once()
        args = mock_notifier.send_message.call_args[0]
        assert "Durum" in args[0] or "DURUM" in args[0] or "Aktif" in args[0]
