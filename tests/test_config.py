from pipeline.config import Settings


def test_defaults_run_without_env(settings):
    assert settings.llm_provider == "fake"
    assert settings.db_url.startswith("sqlite:///") and settings.db_url.endswith("/pipeline.db")
    assert settings.telegram_allowed_user_ids == []


def test_allowed_user_ids_from_comma_list(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "123, 456")
    assert Settings(_env_file=None, data_dir=tmp_path).telegram_allowed_user_ids == [123, 456]


def test_allowed_user_ids_empty_string(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "")
    assert Settings(_env_file=None, data_dir=tmp_path).telegram_allowed_user_ids == []


def test_env_example_copied_to_env_loads(tmp_path):
    # .env.example leaves keys and IDs empty; copying it to .env must still work.
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_ALERT_CHAT_ID=\nDATABASE_URL=\nGEMINI_API_KEY=\n")
    settings = Settings(_env_file=env_file, data_dir=tmp_path)
    assert settings.telegram_alert_chat_id is None
    assert settings.gemini_api_key is None
    assert settings.db_url.startswith("sqlite:///")
