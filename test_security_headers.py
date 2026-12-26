import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def security_client(monkeypatch):
    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        lambda client_ip: (True, 0),
    )

    with TestClient(
        main.app,
        raise_server_exceptions=False,
    ) as client:
        yield client


def assert_security_headers(response):
    assert response.headers["X-Content-Type-Options"] == "nosniff"

    assert response.headers["X-Frame-Options"] == "DENY"

    assert response.headers["Referrer-Policy"] == "no-referrer"

    assert response.headers["Permissions-Policy"] == (
        "camera=(), microphone=(), geolocation=()"
    )


def test_health_cache_control(security_client, monkeypatch):
    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main,
        "check_postgres_health",
        lambda: True,
    )

    response = security_client.get("/health")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["status"] == "ok"

    assert_security_headers(response)


def test_health_failure_cache_control(
    security_client,
    monkeypatch,
):
    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main,
        "check_postgres_health",
        lambda: False,
    )

    response = security_client.get("/health")

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "detail": "Database unavailable"
    }

    assert_security_headers(response)


def test_hsts_production_https(
    security_client,
    monkeypatch,
):
    monkeypatch.setattr(main, "APP_ENV", "production")

    response = security_client.get(
        "https://testserver/openapi.json"
    )

    assert response.status_code == 200

    assert response.headers["Strict-Transport-Security"] == (
        "max-age=300"
    )


def test_hsts_production_http_excluded(
    security_client,
    monkeypatch,
):
    monkeypatch.setattr(main, "APP_ENV", "production")

    response = security_client.get(
        "http://testserver/openapi.json"
    )

    assert response.status_code == 200
    assert "Strict-Transport-Security" not in response.headers


@pytest.mark.parametrize(
    "environment",
    ["development", "testing"],
)
def test_hsts_nonproduction_excluded(
    security_client,
    monkeypatch,
    environment,
):
    monkeypatch.setattr(main, "APP_ENV", environment)

    response = security_client.get(
        "https://testserver/openapi.json"
    )

    assert response.status_code == 200
    assert "Strict-Transport-Security" not in response.headers


def test_security_headers_on_404(security_client):
    response = security_client.get(
        "/nonexistent-security-header-test"
    )

    assert response.status_code == 404

    assert_security_headers(response)


def test_security_headers_on_429(
    security_client,
    monkeypatch,
):
    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        lambda client_ip: (False, 30),
    )

    response = security_client.get("/health")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "30"
    assert response.headers["Cache-Control"] == "no-store"

    assert_security_headers(response)


def test_security_headers_on_500(
    security_client,
    monkeypatch,
):
    def unexpected_failure(client_ip):
        raise RuntimeError("Private test exception")

    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        unexpected_failure,
    )

    monkeypatch.setattr(main, "APP_ENV", "production")

    response = security_client.get(
        "https://testserver/health"
    )

    assert response.status_code == 500

    assert response.json() == {
        "detail": "Internal server error"
    }

    assert "Private test exception" not in response.text
    assert response.headers["Cache-Control"] == "no-store"

    assert response.headers["Strict-Transport-Security"] == (
        "max-age=300"
    )

    assert_security_headers(response)


@pytest.mark.parametrize(
    "path",
    ["/", "/website", "/website/"],
)
def test_frontend_csp_enforced(
    security_client,
    monkeypatch,
    tmp_path,
    path,
):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html></html>",
        encoding="utf-8",
    )

    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)

    response = security_client.get(path)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"

    policy = response.headers["Content-Security-Policy"]

    directives = {
        item.strip()
        for item in policy.split(";")
    }

    expected = {
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "report-uri /csp-report",
        "report-to csp",
    }

    assert directives == expected
    assert "'unsafe-eval'" not in policy
    assert "'unsafe-inline'" not in policy

    assert response.headers["Reporting-Endpoints"] == (
        'csp="/csp-report"'
    )

    assert "Content-Security-Policy-Report-Only" not in (
        response.headers
    )

    assert_security_headers(response)


def test_frontend_head_csp(
    security_client,
    monkeypatch,
    tmp_path,
):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html></html>",
        encoding="utf-8",
    )

    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)

    response = security_client.head("/")

    assert response.status_code == 200
    assert response.content == b""

    assert response.headers["Content-Security-Policy"] == (
        main.FRONTEND_CSP
    )

    assert "Content-Security-Policy-Report-Only" not in (
        response.headers
    )

    assert response.headers["Reporting-Endpoints"] == (
        'csp="/csp-report"'
    )


@pytest.mark.parametrize(
    "path",
    ["/openapi.json", "/docs", "/redoc"],
)
def test_documentation_excluded_from_frontend_csp(
    security_client,
    path,
):
    response = security_client.get(path)

    assert response.status_code == 200

    assert "Content-Security-Policy-Report-Only" not in (
        response.headers
    )

    assert "Content-Security-Policy" not in response.headers
    assert "Reporting-Endpoints" not in response.headers

    assert_security_headers(response)


@pytest.mark.parametrize(
    "content_type",
    [
        "application/csp-report",
        "application/reports+json",
        "application/csp-report; charset=utf-8",
    ],
)
def test_csp_report_accepted(
    security_client,
    content_type,
):
    response = security_client.post(
        "/csp-report",
        content=b"{}",
        headers={
            "Content-Type": content_type
        },
    )

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["Cache-Control"] == "no-store"

    assert_security_headers(response)


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "text/plain",
        "text/html",
    ],
)
def test_csp_report_invalid_content_type(
    security_client,
    content_type,
):
    response = security_client.post(
        "/csp-report",
        content=b"{}",
        headers={
            "Content-Type": content_type
        },
    )

    assert response.status_code == 415
    assert response.headers["Cache-Control"] == "no-store"

    assert_security_headers(response)


def test_csp_report_missing_content_type(security_client):
    response = security_client.post(
        "/csp-report",
        content=b"{}",
    )

    assert response.status_code == 415


def test_csp_report_get_rejected(security_client):
    response = security_client.get("/csp-report")

    assert response.status_code == 405


def test_csp_report_hidden_from_openapi(security_client):
    response = security_client.get("/openapi.json")

    assert response.status_code == 200
    assert "/csp-report" not in response.json()["paths"]