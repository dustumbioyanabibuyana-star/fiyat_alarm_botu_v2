"""
Unit tests for Telegram Setup Wizard (setup_telegram.py).
Tests bot token validation, chat ID polling, config.yaml updating, and end-to-end wizard flow.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
import requests
import yaml

from fiyat_alarm_botu.setup_telegram import (
    validate_bot_token,
    poll_for_chat_id,
    update_config_yaml,
    run_wizard,
)


class TestValidateBotToken:
    """Tests for validate_bot_token function."""

    def test_validate_bot_token_success_200(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_response = MagicMock(spec=requests.Response)
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456789,
                "is_bot": True,
                "first_name": "FiyatAlarmBot",
                "username": "fiyat_alarm_test_bot",
            },
        }
        mock_session.get.return_value = mock_response

        result = validate_bot_token("123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11", session=mock_session)

        assert result is not None
        assert result["username"] == "fiyat_alarm_test_bot"
        assert result["first_name"] == "FiyatAlarmBot"
        assert result["id"] == 123456789
        mock_session.get.assert_called_once()
        assert "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11" in mock_session.get.call_args[0][0]

    def test_validate_bot_token_invalid_401_or_404(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_response = MagicMock(spec=requests.Response)
        mock_response.status_code = 401
        mock_response.json.return_value = {"ok": False, "error_code": 401, "description": "Unauthorized"}
        mock_session.get.return_value = mock_response

        result = validate_bot_token("invalid_token", session=mock_session)
        assert result is None

    def test_validate_bot_token_request_exception(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = requests.RequestException("Connection timed out")

        result = validate_bot_token("123456:valid_format_token", session=mock_session)
        assert result is None

    def test_validate_bot_token_empty_or_whitespace(self):
        mock_session = MagicMock(spec=requests.Session)
        assert validate_bot_token("", session=mock_session) is None
        assert validate_bot_token("   ", session=mock_session) is None
        mock_session.get.assert_not_called()


class TestPollForChatId:
    """Tests for poll_for_chat_id function."""

    def test_poll_for_chat_id_finds_message_immediate(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_response = MagicMock(spec=requests.Response)
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 1001,
                    "message": {
                        "message_id": 1,
                        "from": {"id": 987654321, "first_name": "Ahmet", "username": "ahmet_dev"},
                        "chat": {"id": 987654321, "first_name": "Ahmet", "type": "private"},
                        "text": "/start",
                    },
                }
            ],
        }
        mock_session.get.return_value = mock_response

        output_lines = []
        result = poll_for_chat_id(
            bot_token="test_token",
            session=mock_session,
            timeout_seconds=5,
            poll_interval=0.1,
            print_func=output_lines.append,
        )

        assert result is not None
        chat_id, user_name = result
        assert chat_id == "987654321"
        assert user_name == "Ahmet"

    def test_poll_for_chat_id_channel_post_or_edited_message(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_response = MagicMock(spec=requests.Response)
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 1002,
                    "channel_post": {
                        "message_id": 2,
                        "chat": {"id": -1001234567890, "title": "Fiyat Alarmları Kanalı", "type": "channel"},
                        "text": "test",
                    },
                }
            ],
        }
        mock_session.get.return_value = mock_response

        result = poll_for_chat_id(
            bot_token="test_token",
            session=mock_session,
            timeout_seconds=2,
            poll_interval=0.1,
            print_func=lambda _: None,
        )

        assert result is not None
        chat_id, user_name = result
        assert chat_id == "-1001234567890"
        assert user_name == "Fiyat Alarmları Kanalı"

    def test_poll_for_chat_id_retries_then_succeeds(self):
        mock_session = MagicMock(spec=requests.Session)
        empty_response = MagicMock(spec=requests.Response)
        empty_response.status_code = 200
        empty_response.json.return_value = {"ok": True, "result": []}

        found_response = MagicMock(spec=requests.Response)
        found_response.status_code = 200
        found_response.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 1003,
                    "message": {
                        "message_id": 3,
                        "chat": {"id": 555444333, "first_name": "Mehmet", "username": "mehmet55"},
                        "text": "/start",
                    },
                }
            ],
        }
        # First call empty, second call finds message
        mock_session.get.side_effect = [empty_response, found_response]

        with patch("time.sleep", return_value=None):
            result = poll_for_chat_id(
                bot_token="test_token",
                session=mock_session,
                timeout_seconds=10,
                poll_interval=0.01,
                print_func=lambda _: None,
            )

        assert result == ("555444333", "mehmet55")

    def test_poll_for_chat_id_timeout_returns_none(self):
        mock_session = MagicMock(spec=requests.Session)
        empty_response = MagicMock(spec=requests.Response)
        empty_response.status_code = 200
        empty_response.json.return_value = {"ok": True, "result": []}
        mock_session.get.return_value = empty_response

        # Simulate timeout by running with very short timeout
        with patch("time.sleep", return_value=None):
            result = poll_for_chat_id(
                bot_token="test_token",
                session=mock_session,
                timeout_seconds=0.05,
                poll_interval=0.02,
                print_func=lambda _: None,
            )

        assert result is None


class TestUpdateConfigYaml:
    """Tests for update_config_yaml function."""

    def test_update_config_yaml_preserves_yaml_and_updates_keys(self, tmp_path: Path):
        cfg_file = tmp_path / "config.yaml"
        initial_content = (
            "# Fiyat Alarm Botu Yapılandırma Dosyası\n"
            "telegram:\n"
            '  bot_token: "" # Telegram bot token\n'
            '  chat_id: ""   # Chat ID\n'
            "\n"
            "settings:\n"
            "  interval_seconds: 300\n"
            "  min_discount_tl: 100\n"
        )
        cfg_file.write_text(initial_content, encoding="utf-8")

        success = update_config_yaml(
            config_path=str(cfg_file),
            bot_token="123456:XYZ-ABC",
            chat_id="987654321",
        )

        assert success is True
        updated_content = cfg_file.read_text(encoding="utf-8")
        assert "123456:XYZ-ABC" in updated_content
        assert "987654321" in updated_content

        # Verify YAML integrity
        parsed = yaml.safe_load(updated_content)
        assert parsed["telegram"]["bot_token"] == "123456:XYZ-ABC"
        assert str(parsed["telegram"]["chat_id"]) == "987654321"
        assert parsed["settings"]["interval_seconds"] == 300

    def test_update_config_yaml_creates_telegram_section_if_missing(self, tmp_path: Path):
        cfg_file = tmp_path / "config_no_tg.yaml"
        initial_content = "settings:\n  interval_seconds: 300\n"
        cfg_file.write_text(initial_content, encoding="utf-8")

        success = update_config_yaml(
            config_path=str(cfg_file),
            bot_token="111:TOKEN",
            chat_id="222",
        )

        assert success is True
        parsed = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        assert parsed["telegram"]["bot_token"] == "111:TOKEN"
        assert str(parsed["telegram"]["chat_id"]) == "222"

    def test_update_config_yaml_nonexistent_directory_fails_gracefully(self):
        success = update_config_yaml(
            config_path="nonexistent_dir_12345/sub/config.yaml",
            bot_token="111:TOKEN",
            chat_id="222",
        )
        assert success is False


class TestRunWizard:
    """Tests for run_wizard end-to-end interactive flow."""

    def test_run_wizard_manual_chat_id_success(self, tmp_path: Path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\n", encoding="utf-8")

        inputs = [
            "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",  # Bot token
            "e",                                          # Chat ID'yi biliyor musun? -> Evet
            "999888777",                                  # Chat ID
        ]
        outputs = []

        mock_session = MagicMock(spec=requests.Session)

        # Mock validate_bot_token response
        val_response = MagicMock(spec=requests.Response)
        val_response.status_code = 200
        val_response.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456,
                "is_bot": True,
                "first_name": "TestBot",
                "username": "test_bot",
            },
        }

        # Mock test notification send_message response
        msg_response = MagicMock(spec=requests.Response)
        msg_response.status_code = 200
        msg_response.json.return_value = {"ok": True, "result": {}}

        mock_session.get.return_value = val_response
        mock_session.post.return_value = msg_response

        success = run_wizard(
            config_path=str(cfg_file),
            input_func=lambda _: inputs.pop(0),
            print_func=outputs.append,
            session=mock_session,
        )

        assert success is True
        parsed = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        assert parsed["telegram"]["bot_token"] == "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
        assert str(parsed["telegram"]["chat_id"]) == "999888777"
        # Verify test notification was triggered
        assert mock_session.post.called

    def test_run_wizard_poll_chat_id_success(self, tmp_path: Path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\n", encoding="utf-8")

        inputs = [
            "123456:VALID_TOKEN",  # Bot token
            "h",                    # Chat ID bilmiyorum -> otomatik algıla
        ]
        outputs = []

        mock_session = MagicMock(spec=requests.Session)

        # getMe
        val_response = MagicMock(spec=requests.Response)
        val_response.status_code = 200
        val_response.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456,
                "is_bot": True,
                "first_name": "TestBot",
                "username": "test_bot",
            },
        }

        # getUpdates
        updates_response = MagicMock(spec=requests.Response)
        updates_response.status_code = 200
        updates_response.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 100,
                    "message": {
                        "message_id": 1,
                        "chat": {"id": 12345678, "first_name": "Ali", "username": "alidev"},
                        "text": "/start",
                    },
                }
            ],
        }

        # sendMessage (test message)
        send_response = MagicMock(spec=requests.Response)
        send_response.status_code = 200
        send_response.json.return_value = {"ok": True, "result": {}}

        mock_session.get.side_effect = [val_response, updates_response]
        mock_session.post.return_value = send_response

        with patch("time.sleep", return_value=None):
            success = run_wizard(
                config_path=str(cfg_file),
                input_func=lambda _: inputs.pop(0),
                print_func=outputs.append,
                session=mock_session,
            )

        assert success is True
        parsed = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        assert parsed["telegram"]["bot_token"] == "123456:VALID_TOKEN"
        assert str(parsed["telegram"]["chat_id"]) == "12345678"

    def test_run_wizard_invalid_token_aborts(self, tmp_path: Path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\n", encoding="utf-8")

        inputs = ["invalid_token_xyz"]
        outputs = []

        mock_session = MagicMock(spec=requests.Session)
        val_response = MagicMock(spec=requests.Response)
        val_response.status_code = 401
        val_response.json.return_value = {"ok": False, "description": "Unauthorized"}
        mock_session.get.return_value = val_response

        success = run_wizard(
            config_path=str(cfg_file),
            input_func=lambda _: inputs.pop(0),
            print_func=outputs.append,
            session=mock_session,
        )

        assert success is False

    def test_run_wizard_polling_timeout_fails(self, tmp_path: Path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("telegram:\n  bot_token: ''\n  chat_id: ''\n", encoding="utf-8")

        inputs = [
            "123456:VALID_TOKEN",
            "h",  # Poll
        ]
        outputs = []

        mock_session = MagicMock(spec=requests.Session)
        val_response = MagicMock(spec=requests.Response)
        val_response.status_code = 200
        val_response.json.return_value = {
            "ok": True,
            "result": {"id": 123456, "is_bot": True, "first_name": "TestBot", "username": "test_bot"},
        }

        # getUpdates returns empty
        empty_updates = MagicMock(spec=requests.Response)
        empty_updates.status_code = 200
        empty_updates.json.return_value = {"ok": True, "result": []}

        mock_session.get.side_effect = [val_response, empty_updates, empty_updates]

        with patch("time.sleep", return_value=None):
            with patch("time.time", side_effect=[0, 10, 70]):  # simulate timeout > 60s
                success = run_wizard(
                    config_path=str(cfg_file),
                    input_func=lambda _: inputs.pop(0),
                    print_func=outputs.append,
                    session=mock_session,
                )

        assert success is False
