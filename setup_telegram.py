"""
Telegram Setup Wizard for Fiyat Alarm Botu.
Guides user through BotFather token retrieval, getMe validation,
automatic Chat ID polling via getUpdates, config.yaml saving, and test notification.
"""

import logging
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable, Dict, Optional, Tuple

# Ensure repository root and package are in sys.path
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
_PKG_DIR = str(Path(__file__).resolve().parent)
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

import requests
import yaml

try:
    from fiyat_alarm_botu.notifier import TelegramNotifier
except (ImportError, ValueError):
    from notifier import TelegramNotifier

logger = logging.getLogger(__name__)


def validate_bot_token(
    bot_token: str,
    session: Optional[requests.Session] = None
) -> Optional[Dict[str, Any]]:
    """
    Validates a Telegram Bot Token by calling the getMe API method.

    Returns the bot profile dict if valid, or None if token is invalid or unreachable.
    Example return: {"id": 12345, "is_bot": True, "first_name": "MyBot", "username": "my_bot"}
    """
    token = (bot_token or "").strip()
    if not token or ":" not in token:
        return None

    sess = session or requests.Session()
    url = f"https://api.telegram.org/bot{token}/getMe"

    try:
        response = sess.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if data.get("ok") and isinstance(data.get("result"), dict):
                return data["result"]
        return None
    except requests.RequestException as e:
        logger.error(f"Error validating bot token: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error during bot token validation: {e}")
        return None


def poll_for_chat_id(
    bot_token: str,
    session: Optional[requests.Session] = None,
    timeout_seconds: int = 60,
    poll_interval: float = 2.0,
    print_func: Callable[[str], None] = print,
) -> Optional[Tuple[str, str]]:
    """
    Polls getUpdates on the bot to detect an incoming /start or text message from the user.

    Returns (chat_id, sender_name) if found, or None on timeout.
    """
    token = (bot_token or "").strip()
    if not token:
        return None

    sess = session or requests.Session()
    url = f"https://api.telegram.org/bot{token}/getUpdates"

    start_time = time.time()
    last_update_id: Optional[int] = None

    while (time.time() - start_time) < timeout_seconds:
        try:
            params: Dict[str, Any] = {"timeout": 3}
            if last_update_id is not None:
                params["offset"] = last_update_id + 1

            response = sess.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get("ok"):
                    updates = data.get("result") or []
                    for update in updates:
                        up_id = update.get("update_id")
                        if up_id is not None:
                            last_update_id = up_id

                        msg = (
                            update.get("message")
                            or update.get("channel_post")
                            or update.get("edited_message")
                        )
                        if msg and isinstance(msg, dict):
                            chat = msg.get("chat", {})
                            if chat and "id" in chat:
                                chat_id = str(chat["id"])
                                sender_name = (
                                    chat.get("username")
                                    or chat.get("first_name")
                                    or chat.get("title")
                                    or "Kullanıcı"
                                )
                                return chat_id, str(sender_name)
        except requests.RequestException as e:
            logger.debug(f"Temporary network error during chat ID polling: {e}")
        except Exception as e:
            logger.error(f"Unexpected error during polling: {e}")

        print_func("⏳ Telegram'dan mesaj bekleniyor...")
        time.sleep(poll_interval)

    return None


def update_config_yaml(
    config_path: str,
    bot_token: str,
    chat_id: str
) -> bool:
    """
    Updates the telegram.bot_token and telegram.chat_id in the target YAML config.
    Preserves comments and YAML structure if regex replacement matches existing keys,
    otherwise loads and dumps valid YAML. Always verifies output validity via yaml.safe_load.
    """
    p = Path(config_path)

    if not p.exists():
        if not p.parent.exists():
            return False
        # Create minimal config if file doesn't exist
        minimal_data = {
            "telegram": {
                "bot_token": bot_token,
                "chat_id": chat_id,
            }
        }
        try:
            with open(p, "w", encoding="utf-8") as f:
                yaml.safe_dump(minimal_data, f, allow_unicode=True, sort_keys=False)
            return True
        except Exception as e:
            logger.error(f"Failed to create config file: {e}")
            return False

    try:
        content = p.read_text(encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to read existing config file {config_path}: {e}")
        return False

    has_bot_token = bool(re.search(r"bot_token\s*:", content))
    has_chat_id = bool(re.search(r"chat_id\s*:", content))

    if has_bot_token and has_chat_id:
        new_content = re.sub(
            r'(bot_token:\s*)(["\'].*?["\']|[^\s#\n]*)',
            rf'\1"{bot_token}"',
            content,
        )
        new_content = re.sub(
            r'(chat_id:\s*)(["\'].*?["\']|[^\s#\n]*)',
            rf'\1"{chat_id}"',
            new_content,
        )
    else:
        try:
            data = yaml.safe_load(content) or {}
            if not isinstance(data, dict):
                data = {}
            if "telegram" not in data or not isinstance(data["telegram"], dict):
                data["telegram"] = {}
            data["telegram"]["bot_token"] = bot_token
            data["telegram"]["chat_id"] = chat_id
            new_content = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        except Exception as e:
            logger.error(f"Failed to parse and update config dict: {e}")
            return False

    # Validate resulting content
    try:
        parsed = yaml.safe_load(new_content)
        if not parsed or "telegram" not in parsed:
            return False
        if parsed["telegram"].get("bot_token") != bot_token:
            return False
        if str(parsed["telegram"].get("chat_id")) != str(chat_id):
            return False
    except Exception as e:
        logger.error(f"YAML validation failed on updated content: {e}")
        return False

    try:
        p.write_text(new_content, encoding="utf-8")
        return True
    except Exception as e:
        logger.error(f"Failed to write updated config file: {e}")
        return False


def run_wizard(
    config_path: str = "fiyat_alarm_botu/config.yaml",
    input_func: Callable[[str], str] = input,
    print_func: Callable[[str], None] = print,
    session: Optional[requests.Session] = None,
) -> bool:
    """
    Runs the interactive CLI setup wizard for Telegram integration.
    Steps:
      1. Explains @BotFather instructions.
      2. Prompts user for bot token.
      3. Validates token via validate_bot_token.
      4. Asks for chat ID or polls getUpdates.
      5. Saves token and chat_id into config.yaml.
      6. Sends test notification via TelegramNotifier.
    """
    target_path = Path(config_path)
    if not target_path.exists():
        if Path("config.yaml").exists():
            target_path = Path("config.yaml")
        elif (Path(__file__).parent / "config.yaml").exists():
            target_path = Path(__file__).parent / "config.yaml"
    final_config_path = str(target_path)

    print_func("=" * 60)
    print_func("🤖 FİYAT ALARM BOTU - TELEGRAM KURULUM SİHİRBAZI")
    print_func("=" * 60)

    print_func("\nAdım 1: Bot Oluşturma & Token Alma")
    print_func("1. Telegram uygulamasında @BotFather botunu açın: https://t.me/BotFather")
    print_func("2. '/newbot' komutunu gönderin ve botunuza bir isim ve kullanıcı adı belirleyin.")
    print_func("3. BotFather'ın size vereceği HTTP API Token'ını kopyalayın.\n")

    token_input = input_func("Lütfen Telegram Bot Token'ınızı girin: ").strip()
    if not token_input:
        print_func("❌ Token boş bırakılamaz! Kurulum iptal edildi.")
        return False

    print_func("🔍 Bot token doğrulanıyor...")
    bot_info = validate_bot_token(token_input, session=session)
    if not bot_info:
        print_func("❌ Geçersiz bot token'ı veya Telegram API'ye erişilemedi! Lütfen token'ı kontrol edin.")
        return False

    bot_name = bot_info.get("first_name", "Bot")
    bot_username = bot_info.get("username", "")
    print_func(f"✅ Bot doğrulandı: {bot_name} (@{bot_username})")

    # Step 2: Chat ID
    print_func("\nAdım 2: Telegram Chat ID Belirleme")
    knows_chat = input_func("Chat ID'nizi zaten biliyor musunuz? (e/h): ").strip().lower()

    chat_id: str
    if knows_chat in ("e", "evet", "y", "yes"):
        chat_id_input = input_func("Lütfen Chat ID'nizi girin: ").strip()
        if not chat_id_input:
            print_func("❌ Chat ID boş bırakılamaz!")
            return False
        chat_id = chat_id_input
    else:
        print_func(f"\nOtomatik Chat ID Algılama:")
        print_func(f"1. Telegram uygulamasında botunuza gidin: https://t.me/{bot_username}")
        print_func("2. Bota '/start' veya herhangi bir mesaj gönderin.")
        print_func("⏳ Mesajınız bekleniyor (60 saniye zaman aşımı)...")

        poll_res = poll_for_chat_id(
            bot_token=token_input,
            session=session,
            timeout_seconds=60,
            poll_interval=2.0,
            print_func=print_func,
        )
        if not poll_res:
            print_func("❌ Zaman aşımı: Mesaj algılanamadı. Lütfen bota /start yazdığınızdan emin olun.")
            return False

        detected_chat_id, user_display = poll_res
        chat_id = detected_chat_id
        print_func(f"✅ Mesaj algılandı! Chat ID: {chat_id} ({user_display})")

    # Step 3: Save configuration
    print_func(f"\nAdım 3: Yapılandırma Dosyası Güncelleniyor...")
    if not update_config_yaml(final_config_path, token_input, chat_id):
        print_func(f"❌ Yapılandırma dosyası ({final_config_path}) kaydedilemedi!")
        return False
    print_func(f"✅ Yapılandırma başarıyla kaydedildi: {final_config_path}")

    # Step 4: Test notification
    print_func("\nAdım 4: Test Bildirimi Gönderiliyor...")
    notifier = TelegramNotifier(bot_token=token_input, chat_id=chat_id, session=session)
    if not notifier.send_test_message():
        print_func("⚠️ Test bildirimi iletilemedi. Lütfen botun Telegram'da engellenmediğinden emin olun.")
        return False

    print_func("✅ Test bildirimi başarıyla iletildi!")
    print_func("\n🎉 Tebrikler! Fiyat Alarm Botu Telegram entegrasyonu başarıyla tamamlandı.")
    print_func("Botu çalıştırmak için:")
    print_func("  1. Klasörün içindeyseniz : python main.py")
    print_func("  2. Çift tıklayarak       : run_bot.bat")
    print_func("  3. Ana dizindeyseniz     : python -m fiyat_alarm_botu")
    print_func("=" * 60)
    return True


if __name__ == "__main__":
    run_wizard()
