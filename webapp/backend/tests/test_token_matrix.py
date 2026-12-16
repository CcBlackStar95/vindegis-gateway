"""Token validation must reject invalid credentials on every protected route.

The route table and fakes are reused from ``test_authz_matrix`` so this module
stays focused on token-level failures rather than duplicating the API surface.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.services.auth import _audience_ok
from test_authz_matrix import (  # noqa: F401 - fixture is imported for discovery
    ROUTES,
    create_service,
    external_fakes,
    request_body,
    resolve,
    send,
)


def _invalid_token(case: str, token_factory, other_key) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    if case == "expired":
        return "token_expired", token_factory(exp=now - timedelta(minutes=5))
    if case == "future_nbf":
        return "token_not_yet_valid", token_factory(nbf=now + timedelta(minutes=5))
    if case == "wrong_issuer":
        return "invalid_issuer", token_factory(
            iss="https://other.test/realms/vindegis"
        )
    if case == "wrong_audience":
        return "invalid_audience", token_factory(
            aud="account", azp="another-client"
        )
    if case == "refresh_type":
        return "invalid_token_type", token_factory(typ="Refresh")
    if case == "bad_signature":
        return "invalid_signature", token_factory(key=other_key)
    raise AssertionError(f"unknown case: {case}")


@pytest.mark.parametrize(
    "case",
    [
        "expired",
        "future_nbf",
        "wrong_issuer",
        "wrong_audience",
        "refresh_type",
        "bad_signature",
    ],
)
def test_every_protected_route_rejects_invalid_tokens(
    client,
    auth_headers,
    token_factory,
    other_key,
    external_fakes,
    case,
):
    service = create_service(client, auth_headers, "tok")
    external_fakes.clear()

    expected_code, token = _invalid_token(case, token_factory, other_key)
    headers = {"Authorization": f"Bearer {token}"}

    for method, template, _ in ROUTES:
        path = resolve(template, service)
        body = request_body(client, auth_headers, method, template, service)
        response = send(client, method, path, headers, body)
        assert response.status_code == 401, f"{case} {method} {path}: {response.text}"
        detail = response.json()["detail"]
        assert detail["code"] == expected_code, f"{case} {method} {path}: {detail}"

    external_fakes.assert_untouched()


def _audience_settings(**overrides) -> Settings:
    values = {
        "keycloak_client_id": "vindegis-admin",
        "keycloak_audience": "",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_audience_helper_accepts_azp_only():
    assert _audience_ok({"azp": "vindegis-admin"}, _audience_settings()) is True


def test_audience_helper_accepts_an_audience_list():
    claims = {"aud": ["other-client", "vindegis-admin"], "azp": "other-client"}
    assert _audience_ok(claims, _audience_settings()) is True


def test_audience_helper_accepts_matching_aud_even_with_wrong_azp():
    claims = {"aud": "vindegis-admin", "azp": "wrong-client"}
    assert _audience_ok(claims, _audience_settings()) is True


def test_audience_helper_allows_any_token_without_an_expected_audience():
    settings = _audience_settings(keycloak_client_id="", keycloak_audience="")
    assert settings.expected_audiences == []
    assert _audience_ok({}, settings) is True
    assert _audience_ok({"aud": "anything", "azp": "other"}, settings) is True
