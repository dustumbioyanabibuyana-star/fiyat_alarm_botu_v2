"""
Unit tests for Phase 3: Price Charts, Fake Discount Filter, and Visual Analytics.
Tests Matplotlib chart rendering, fake discount detection, and Telegram photo dispatch.
"""

from unittest.mock import MagicMock, patch
import pytest

from database import Database
from notifier import TelegramNotifier
from telegram_bot import TelegramBotService
from chart_generator import generate_price_chart
from analytics import analyze_discount


@pytest.fixture
def temp_db(tmp_path):
    db_file = str(tmp_path / "phase3_test.db")
    db = Database(db_file)
    db.init_db()
    return db


@pytest.fixture
def sample_product_with_history(temp_db):
    """Creates a sample product with multiple price history snapshots."""
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/sample-gpu.html",
        title="ASUS TUF RTX 5080 16GB",
        store="Vatan",
        normal_price=65000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    # Add historical points
    temp_db.record_history(prod["id"], 66000.0, "Liste Fiyatı", "2026-10-01 10:00:00")
    temp_db.record_history(prod["id"], 65000.0, "Normal", "2026-10-05 10:00:00")
    temp_db.record_history(prod["id"], 62000.0, "Haftasonu İndirimi", "2026-10-12 10:00:00")
    temp_db.record_history(prod["id"], 58999.0, "Gece İndirimi", "2026-10-20 22:00:00")

    return prod


def test_generate_price_chart_returns_valid_png(temp_db, sample_product_with_history):
    """Verifies that generate_price_chart returns valid PNG binary image bytes."""
    history = temp_db.get_product_history(sample_product_with_history["id"])
    png_bytes = generate_price_chart(sample_product_with_history, history)

    assert isinstance(png_bytes, bytes)
    assert len(png_bytes) > 500
    # Check PNG magic header bytes
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_generate_price_chart_single_point(temp_db):
    """Verifies chart generator handles products with only a single recorded history point."""
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/single-point.html",
        title="Single Point Item",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    history = temp_db.get_product_history(prod["id"])
    png_bytes = generate_price_chart(prod, history)

    assert isinstance(png_bytes, bytes)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_fake_discount_detection_flagged(temp_db):
    """
    Tests detecting artificial price inflation before discount:
    Product was 10.000 TL for days. Seller spikes to 15.000 TL, then "drops" to 11.000 TL.
    Even though 15k -> 11k looks like a discount, it's 1.000 TL above the 10k baseline!
    """
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/fake-deal.html",
        title="Şişirilmiş Fiyatlı Ürün",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    # Pre-seed history around 10.000 TL
    temp_db.record_history(prod["id"], 10000.0, "Normal", "2026-10-01 10:00:00")
    temp_db.record_history(prod["id"], 9950.0, "Normal", "2026-10-05 10:00:00")
    temp_db.record_history(prod["id"], 10000.0, "Normal", "2026-10-10 10:00:00")
    temp_db.record_history(prod["id"], 15000.0, "Suni Artış", "2026-10-15 10:00:00")

    analysis = analyze_discount(
        db=temp_db,
        product_id=prod["id"],
        new_price=11000.0,
        claimed_old_price=15000.0,
    )

    assert analysis["is_fake"] is True
    assert "şişirilmiş" in analysis["verdict"].lower() or "sahte" in analysis["verdict"].lower() or "suni" in analysis["verdict"].lower()
    assert analysis["median_price"] == 10000.0
    assert "compact_badge" in analysis
    assert "SAHTE İNDİRİM" in analysis["compact_badge"]
    assert "Normalden pahalı" in analysis["compact_badge"]


def test_compact_badge_all_time_lowest(temp_db):
    """Tests compact badge generation for an all-time record lowest price."""
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/atl-deal.html",
        title="Tarihi Dip Ürün",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    temp_db.record_history(prod["id"], 10000.0, "Normal", "2026-10-01 10:00:00")
    temp_db.record_history(prod["id"], 9500.0, "Normal", "2026-10-05 10:00:00")

    analysis = analyze_discount(
        db=temp_db,
        product_id=prod["id"],
        new_price=8000.0,
        claimed_old_price=9500.0,
    )

    assert analysis["is_fake"] is False
    assert "compact_badge" in analysis
    assert "REKOR DİP" in analysis["compact_badge"]
    assert "Tüm zamanların en ucuzu" in analysis["compact_badge"]


def test_compact_badge_window_lowest_with_date(temp_db):
    """Tests compact badge when new price is the lowest in recent window (e.g. 30+ days)."""
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/window-deal.html",
        title="Dönemsel Dip Ürün",
        store="Vatan",
        normal_price=12000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    # 50 days ago was 8.000 TL, then climbed to 12.000 TL, now drops to 8.500 TL
    temp_db.record_history(prod["id"], 8000.0, "Eski Dip", "2026-09-01 10:00:00")
    temp_db.record_history(prod["id"], 12000.0, "Pahalı", "2026-10-01 10:00:00")
    temp_db.record_history(prod["id"], 11500.0, "Normal", "2026-10-10 10:00:00")

    analysis = analyze_discount(
        db=temp_db,
        product_id=prod["id"],
        new_price=8500.0,
        claimed_old_price=11500.0,
    )

    assert analysis["is_fake"] is False
    assert "compact_badge" in analysis
    assert "günün en ucuzu" in analysis["compact_badge"] or "bu fiyattaydı" in analysis["compact_badge"] or "REKOR DİP" in analysis["compact_badge"]


def test_notifier_renders_compact_badge():
    """Verifies TelegramNotifier uses compact_badge single-line format when present."""
    notifier = TelegramNotifier(
        bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        chat_id="987654321",
    )
    sample_prod = {
        "id": 1,
        "url": "https://www.vatanbilgisayar.com/test-prod.html",
        "title": "ASUS RTX 5080",
        "store": "Vatan",
        "category": "Ekran Kartı",
        "is_in_stock": 1,
    }

    fake_analysis = {
        "is_fake": True,
        "median_price": 54000.0,
        "compact_badge": "⚠️ <b>SAHTE İNDİRİM:</b> Normalden pahalı (+4.500 TL) | Gerçek dip: 52.800 TL (11 Eki)",
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    with patch.object(notifier.session, "post", return_value=mock_resp) as mock_post:
        notifier.send_price_drop(
            product=sample_prod,
            old_price=64000.0,
            new_price=58500.0,
            fake_analysis=fake_analysis,
        )
        payload = mock_post.call_args[1]["json"]
        text = payload["text"]
        assert "⚠️ <b>SAHTE İNDİRİM:</b> Normalden pahalı (+4.500 TL) | Gerçek dip: 52.800 TL (11 Eki)" in text
        # Make sure the old lengthy explanation is NOT in the text
        assert "Fiyat son günlerde şişirilip indirilmiş olabilir" not in text


def test_real_discount_confirmed(temp_db):
    """
    Tests legitimate price drops below historical median:
    Product baseline is 10.000 TL, drops to 8.000 TL.
    """
    prod, _, _ = temp_db.upsert_product(
        url="https://www.vatanbilgisayar.com/real-deal.html",
        title="Gerçek İndirimli Ürün",
        store="Vatan",
        normal_price=10000.0,
        campaign_price=None,
        campaign_name=None,
        is_in_stock=True,
    )
    temp_db.record_history(prod["id"], 10000.0, "Normal", "2026-10-01 10:00:00")
    temp_db.record_history(prod["id"], 10000.0, "Normal", "2026-10-05 10:00:00")

    analysis = analyze_discount(
        db=temp_db,
        product_id=prod["id"],
        new_price=8000.0,
        claimed_old_price=10000.0,
    )

    assert analysis["is_fake"] is False
    assert analysis["real_discount_pct"] >= 19.9
    assert "gerçek" in analysis["verdict"].lower() or "fırsat" in analysis["verdict"].lower()


def test_telegram_send_photo():
    """Verifies TelegramNotifier send_photo method sends multipart photo payload."""
    notifier = TelegramNotifier(
        bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        chat_id="987654321",
    )

    fake_resp = MagicMock()
    fake_resp.status_code = 200

    dummy_png = b"\x89PNG\r\n\x1a\nfakeimagebytes"
    with patch.object(notifier.session, "post", return_value=fake_resp) as mock_post:
        success = notifier.send_photo(photo_bytes=dummy_png, caption="<b>Test Grafik</b>")

        assert success is True
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert "sendPhoto" in args[0]
        assert "data" in kwargs
        assert kwargs["data"]["chat_id"] == "987654321"
        assert kwargs["data"]["caption"] == "<b>Test Grafik</b>"
        assert "files" in kwargs
        assert "photo" in kwargs["files"]


def test_cmd_grafik(temp_db, sample_product_with_history):
    """Verifies that /grafik <id> triggers chart generation and dispatches photo."""
    mock_notifier = MagicMock(spec=TelegramNotifier)
    mock_notifier.chat_id = "12345678"
    mock_notifier.is_configured.return_value = True
    mock_notifier.send_photo.return_value = True

    bot = TelegramBotService(notifier=mock_notifier, db=temp_db)

    reply = bot.handle_message("12345678", f"/grafik {sample_product_with_history['id']}")

    assert "hazırlandı" in reply.lower() or "gönderildi" in reply.lower()
    mock_notifier.send_photo.assert_called_once()
    called_photo_bytes = mock_notifier.send_photo.call_args[1]["photo_bytes"]
    assert called_photo_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_cmd_analiz(temp_db, sample_product_with_history):
    """Verifies that /analiz <id> outputs statistical discount breakdown and median."""
    mock_notifier = MagicMock(spec=TelegramNotifier)
    mock_notifier.chat_id = "12345678"
    mock_notifier.is_configured.return_value = True

    bot = TelegramBotService(notifier=mock_notifier, db=temp_db)

    reply = bot.handle_message("12345678", f"/analiz {sample_product_with_history['id']}")

    assert "ASUS TUF RTX 5080" in reply
    assert "Medyan" in reply or "medyan" in reply or "Ortalama" in reply
    assert "En Düşük" in reply or "Dip" in reply
