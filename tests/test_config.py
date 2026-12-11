import os
from pathlib import Path

import pytest

from app.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings_sources(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.casefold() in {"google_api_key", "data_dir"}:
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


def test_default_data_dir():
    assert Settings().data_dir == Path("data")


def test_missing_api_key():
    assert Settings().google_api_key is None


def test_dotenv_loads_data_path_with_spaces(tmp_path):
    data_dir = tmp_path / "local PDF data"
    Path(".env").write_text(f'DATA_DIR="{data_dir.as_posix()}"\n', encoding="utf-8")

    assert Settings().data_dir == data_dir


def test_process_environment_overrides_dotenv(monkeypatch):
    Path(".env").write_text("GOOGLE_API_KEY=dotenv-test-key\nDATA_DIR=dotenv-data\n", encoding="utf-8")
    assert Settings().google_api_key.get_secret_value() == "dotenv-test-key"
    monkeypatch.setenv("GOOGLE_API_KEY", "environment-test-key")
    monkeypatch.setenv("DATA_DIR", "environment-data")

    settings = Settings()

    assert settings.google_api_key.get_secret_value() == "environment-test-key"
    assert settings.data_dir == Path("environment-data")


def test_blank_dotenv_key_is_absent():
    Path(".env").write_text("GOOGLE_API_KEY=\n", encoding="utf-8")

    assert Settings().google_api_key is None


@pytest.mark.parametrize("blank_key", ["", "  "])
def test_blank_environment_key_overrides_dotenv(monkeypatch, blank_key):
    Path(".env").write_text("GOOGLE_API_KEY=dotenv-test-key\n", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_API_KEY", blank_key)

    assert Settings().google_api_key is None


def test_settings_representations_redact_key(monkeypatch):
    fake_key = "fake-test-key-for-redaction"
    monkeypatch.setenv("GOOGLE_API_KEY", fake_key)

    settings = Settings()

    assert settings.google_api_key.get_secret_value() == fake_key
    for representation in (str(settings), repr(settings), settings.model_dump_json()):
        assert fake_key not in representation
        assert "**********" in representation
