import pytest

from app.config import get_settings
from app.services import secrets


def test_missing_secret_key_fails_closed_outside_dev(monkeypatch):
    secrets.reset_fernet()
    monkeypatch.setenv("WEBAPP_SECRET_KEY", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(secrets.SecretsError):
            secrets.encrypt("value")
    finally:
        secrets.reset_fernet()
        get_settings.cache_clear()


@pytest.mark.parametrize(
    "value",
    [
        "generate-a-32-byte-hex-secret-with-openssl-rand-hex-32",
        "change-me",
        "short",
    ],
)
def test_placeholder_or_short_secret_key_is_rejected(value):
    with pytest.raises(secrets.SecretsError):
        secrets.validate_secret_key(value)


def test_random_secret_key_is_accepted():
    secrets.validate_secret_key("8f1c2a54d0b94e6f9a3c7d51e28b40f6a1c95d3e7b02648f9c1d5a3e7b02468d")


def _use_keys(monkeypatch, current: str, previous: str = "") -> None:
    secrets.reset_fernet()
    get_settings.cache_clear()
    monkeypatch.setenv("WEBAPP_SECRET_KEY", current)
    monkeypatch.setenv("WEBAPP_SECRET_KEY_PREVIOUS", previous)
    get_settings.cache_clear()
    secrets.reset_fernet()


def test_previous_key_decrypts_and_reencrypts(monkeypatch):
    _use_keys(monkeypatch, "old-key")
    ciphertext = secrets.encrypt("value")
    _use_keys(monkeypatch, "new-key", "old-key")
    assert secrets.decrypt(ciphertext) == "value"
    rotated = secrets.reencrypt(ciphertext)
    _use_keys(monkeypatch, "new-key")
    assert secrets.decrypt(rotated) == "value"


def test_wrong_key_without_previous_fails_closed(monkeypatch):
    _use_keys(monkeypatch, "old-key")
    ciphertext = secrets.encrypt("value")
    _use_keys(monkeypatch, "new-key")
    with pytest.raises(secrets.SecretsError):
        secrets.decrypt(ciphertext)
