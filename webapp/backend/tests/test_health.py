def test_health_reports_database(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "webapp-backend"
    assert body["database"] == {"status": "ok", "detail": None}
    assert body["gateway"]["status"] == "unknown"


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def assert_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value
    assert response.headers["Cache-Control"] == "no-store"


def test_health_sets_security_headers(client):
    assert_security_headers(client.get("/api/health"))


def test_me_sets_security_headers(client, auth_headers):
    response = client.get("/api/me", headers=auth_headers(("vindegis-viewer",)))

    assert response.status_code == 200
    assert_security_headers(response)


def test_error_responses_set_security_headers(client):
    response = client.get("/api/me")

    assert response.status_code == 401
    assert_security_headers(response)
