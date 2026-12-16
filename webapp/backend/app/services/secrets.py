import base64
import hashlib
import logging
import threading

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

log = logging.getLogger("webapp.secrets")

class SecretsError(Exception):
    pass


PLACEHOLDER_MARKERS = (
    "generate-a-",
    "change-me",
    "changeme",
    "placeholder",
    "replace-me",
    "example-secret",
)
MIN_SECRET_KEY_LENGTH = 16


def validate_secret_key(value: str) -> None:
    """Refuse a copied example/short key outside development.

    Any non-Fernet string is hashed into a deterministic key, so a placeholder
    left in .env would silently encrypt panel secrets with a published value.
    """
    lowered = value.lower()
    if len(value) < MIN_SECRET_KEY_LENGTH or any(
        marker in lowered for marker in PLACEHOLDER_MARKERS
    ):
        raise SecretsError(
            "WEBAPP_SECRET_KEY is a placeholder or too short; generate one with: "
            "openssl rand -hex 32"
        )


_fernet: Fernet | None = None
_previous_fernets: tuple[Fernet, ...] | None = None
_fernet_lock = threading.Lock()
_ephemeral_warned = False


def _build(value: str | None, allow_ephemeral: bool) -> Fernet:
    global _ephemeral_warned
    if not value:
        if not allow_ephemeral:
            raise SecretsError("WEBAPP_SECRET_KEY is required to read or write service secrets")
        if not _ephemeral_warned:
            log.warning(
                "WEBAPP_SECRET_KEY is not set: encrypted values use an ephemeral key "
                "and will not survive a restart"
            )
            _ephemeral_warned = True
        return Fernet(Fernet.generate_key())
    raw = value.encode("utf-8")
    try:
        return Fernet(raw)
    except (ValueError, TypeError):
        digest = hashlib.sha256(raw).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        with _fernet_lock:
            if _fernet is None:
                settings = get_settings()
                _fernet = _build(settings.secret_key, allow_ephemeral=settings.dev)
    return _fernet


def get_previous_fernets() -> tuple[Fernet, ...]:
    global _previous_fernets
    if _previous_fernets is None:
        with _fernet_lock:
            if _previous_fernets is None:
                settings = get_settings()
                values = [
                    value.strip()
                    for value in settings.secret_key_previous.split(",")
                    if value.strip()
                ]
                _previous_fernets = tuple(
                    _build(value, allow_ephemeral=False) for value in values
                )
    return _previous_fernets


def reset_fernet() -> None:
    global _fernet, _previous_fernets
    with _fernet_lock:
        _fernet = None
        _previous_fernets = None


def encrypt(value: str) -> str:
    return get_fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(value: str) -> str:
    last_error: Exception | None = None
    for fernet in (get_fernet(), *get_previous_fernets()):
        try:
            return fernet.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            last_error = exc
    raise SecretsError("encrypted value cannot be read with the configured key") from last_error


def reencrypt(value: str) -> str:
    return encrypt(decrypt(value))


def mask(value: str) -> str:
    return "***" if value else ""
