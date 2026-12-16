import pytest
from pydantic import ValidationError

from app.config import TIMEOUT_MAX_SECONDS, Settings

TIMEOUT_FIELDS = (
    "compose_timeout_seconds",
    "gateway_timeout_seconds",
    "gateway_health_timeout_seconds",
    "keycloak_timeout_seconds",
)


@pytest.mark.parametrize("field", TIMEOUT_FIELDS)
@pytest.mark.parametrize("value", [0, -1, TIMEOUT_MAX_SECONDS + 1])
def test_timeout_settings_reject_non_positive_and_excessive_values(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


@pytest.mark.parametrize("field", TIMEOUT_FIELDS)
def test_timeout_settings_accept_the_bounds(field):
    assert getattr(Settings(_env_file=None, **{field: 1}), field) == 1
    assert (
        getattr(Settings(_env_file=None, **{field: TIMEOUT_MAX_SECONDS}), field)
        == TIMEOUT_MAX_SECONDS
    )


def test_public_gateway_url_is_absolute_and_has_no_credentials_or_query():
    settings = Settings(
        _env_file=None,
        public_gateway_url="https://gateway.example/proxy-gateway/",
    )
    assert settings.public_gateway_url == "https://gateway.example/proxy-gateway"

    for value in (
        "/relative",
        "ftp://gateway.example/base",
        "https://user:secret@gateway.example/base",
        "https://gateway.example/base/?token=x",
        "https://gateway.example/base/#fragment",
        "https://gateway.example/ba\nse",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, public_gateway_url=value)


def test_public_gateway_url_derives_from_the_client_websocket_url():
    settings = Settings(
        _env_file=None,
        client_gateway_ws_url="wss://gateway.example/proxy-gateway/tunnel",
    )
    assert settings.resolved_public_gateway_url == "https://gateway.example/proxy-gateway"

    root = Settings(
        _env_file=None,
        client_gateway_ws_url="wss://gateway.example/tunnel",
    )
    assert root.resolved_public_gateway_url == "https://gateway.example"

    plain = Settings(_env_file=None, client_gateway_ws_url="")
    assert plain.resolved_public_gateway_url == ""


def test_explicit_public_gateway_url_wins_over_derivation():
    settings = Settings(
        _env_file=None,
        public_gateway_url="https://public.example/edge",
        client_gateway_ws_url="wss://internal.example/proxy-gateway/tunnel",
    )
    assert settings.resolved_public_gateway_url == "https://public.example/edge"
