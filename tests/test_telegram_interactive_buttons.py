"""
Tests for Telegram Interactive Inline Buttons, Callbacks, and /firsatlar command.
"""

import os
import sqlite3
import pytest
from unittest.mock import MagicMock, patch

from database import Database
from notifier import TelegramNotifier
from telegram_bot import TelegramBotService


@pytest.fixture
def test_db(tmp_path):
    db_file = tmp_path / "test_tracker.db"
    db = Database(str(db_file))
    db.init_db()
    return db


@pytest.fixture
def notifier():
    return TelegramNotifier(bot_token="test_token", chat_id="12345678")


@pytest.fixture
def bot_service(notifier, test_db):
    engine_mock = MagicMock()
    engine_mock.target_alerts = []
    return TelegramBotService(notifier=notifier, db=test_db, engine=engine_mock)


class TestDatabaseTopDiscountsAndMute:
    def test_mute_product(self, test_db):
        prod, _, _ = test_db.upsert_product(
            url="https://www.vatanbilgisayar.com/test-prod.html",
            title="Test GPU 1",
            store="Vatan",
            normal_price=10000.0,
            category="Ekran Kartı",
        )
        assert prod["is_muted"] == 0

        # Mute product
        test_db.mute_product(prod["id"])
        updated = test_db.get_product_by_id(prod["id"])
        assert updated["is_muted"] == 1

        # Unmute product
        test_db.unmute_product(prod["id"])
        updated = test_db.get_product_by_id(prod["id"])
        assert updated["is_muted"] == 0

    def test_get_top_discounts(self, test_db):
        # Insert 2 products with discounts (normal_price > current_price)
        test_db.upsert_product(
            url="https://vatan.com/1",
            title="GPU 1",
            store="Vatan",
            normal_price=10000.0,
            campaign_price=7000.0,  # 3000 TL saving
            category="Ekran Kartı",
        )

        test_db.upsert_product(
            url="https://vatan.com/2",
            title="GPU 2",
            store="Vatan",
            normal_price=20000.0,
            campaign_price=15000.0,  # 5000 TL saving
            category="Ekran Kartı",
        )

        top = test_db.get_top_discounts(limit=5, hours=24)
        assert len(top) >= 2
        # Highest savings first
        assert top[0]["title"] == "GPU 2"
        assert top[0]["saving"] == 5000.0


class TestNotifierInlineKeyboards:
    def test_create_deal_keyboard(self, notifier):
        keyboard = notifier.create_deal_keyboard(
            product_url="https://www.vatanbilgisayar.com/test.html",
            product_id=42,
        )
        assert "inline_keyboard" in keyboard
        rows = keyboard["inline_keyboard"]
        assert len(rows) >= 2
        
        # Row 1: Mute button and Chart
        row1_texts = [btn["text"] for btn in rows[0]]
        assert any("Sustur" in t for t in row1_texts)
        assert any("Grafi" in t for t in row1_texts)
        assert rows[0][0]["callback_data"] == "mute:42"
        
        # Row 2: Store link (Ürünü İncele / Satın Al)
        row2_texts = [btn["text"] for btn in rows[1]]
        assert any("Ürüne Git" in t for t in row2_texts)
        assert rows[1][0]["url"] == "https://www.vatanbilgisayar.com/test.html"


class TestTelegramBotCallbacksAndFirsatlar:
    def test_handle_firsatlar_command(self, bot_service, test_db):
        test_db.upsert_product(
            url="https://vatan.com/deal",
            title="Super GPU",
            store="Vatan",
            normal_price=10000.0,
            campaign_price=6000.0,
            category="Ekran Kartı",
        )

        with patch.object(bot_service.notifier, "send_message") as mock_send:
            bot_service.handle_command("/firsatlar", "12345678")
            # handle_command sends through return text in handle_message, or if polled
            res = bot_service.handle_message("12345678", "/firsatlar")
            assert "GÜNÜN EN BÜYÜK FIRSATLARI" in res
            assert "Super GPU" in res

    def test_process_callback_mute(self, bot_service, test_db):
        prod, _, _ = test_db.upsert_product(
            url="https://vatan.com/mute-me",
            title="Noisy RAM",
            store="Vatan",
            normal_price=5000.0,
            category="RAM",
        )
        callback_query = {
            "id": "cb_999",
            "from": {"id": 12345678},
            "data": f"mute:{prod['id']}",
            "message": {"chat": {"id": 12345678}},
        }

        with patch.object(bot_service, "answer_callback_query") as mock_answer, \
             patch.object(bot_service.notifier, "send_message") as mock_send:
            bot_service.process_callback_query(callback_query)
            mock_answer.assert_called_once_with("cb_999", text="Ürün sessize alındı 🔕")
            updated = test_db.get_product_by_id(prod["id"])
            assert updated["is_muted"] == 1

    def test_process_callback_chart(self, bot_service, test_db):
        prod, _, _ = test_db.upsert_product(
            url="https://vatan.com/chart-me",
            title="Chart GPU",
            store="Vatan",
            normal_price=12000.0,
            category="Ekran Kartı",
        )
        callback_query = {
            "id": "cb_888",
            "from": {"id": 12345678},
            "data": f"chart:{prod['id']}",
            "message": {"chat": {"id": 12345678}},
        }

        with patch.object(bot_service, "answer_callback_query") as mock_answer, \
             patch.object(bot_service.notifier, "send_photo") as mock_photo:
            bot_service.process_callback_query(callback_query)
            mock_answer.assert_called_once()
            mock_photo.assert_called_once()
