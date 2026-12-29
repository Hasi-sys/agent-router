import os
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from main import app
from fastapi import HTTPException

client = TestClient(app)


def test_health():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "connected"

def test_version():
    response = client.get("/version")

    assert response.status_code == 200
    assert response.json()["version"] == "0.1.0"
    assert response.json()["stage"] == "MVP"

def test_config():
    response = client.get("/config", headers={"x-api-key": os.getenv("ROUTER_API_KEY", "")})

    assert response.status_code == 200
    assert "hunter_configured" in response.json()
    assert "apollo_configured" in response.json()
    assert "pdl_configured" in response.json()

def test_requests_requires_api_key():
    response = client.get(
        "/requests",
        headers={"x-api-key": "invalid-test-key"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"

def test_request_not_found():
    response = client.get(
        "/requests/00000000-0000-0000-0000-000000000000",
        headers={"x-api-key": "invalid-test-key"}
    )

    assert response.status_code == 401

def test_requests_without_api_key():
    response = client.get("/requests")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"

def test_stats_requires_api_key():
    response = client.get(
        "/stats",
        headers={"x-api-key": "invalid-test-key"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"

def test_enrich_rejects_impossible_constraints():
    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["verified_email"],
            "max_cost": 0.01,
            "max_latency_ms": 100
        }
    )

    assert response.status_code == 400
    assert response.json()["status"] == "rejected"
    assert response.json()["reason"] == "no_valid_provider"

def test_enrich_latency_fallback(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    monkeypatch.setattr(
        main,
        "call_apollo",
        lambda domain, timeout_seconds=10.0: {
            "organization": {
                "name": "Fallback Company",
                "domain": domain,
                "employee_count": 100,
            }
        },
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 100,
            "max_latency_ms": 1000,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["provider"] == "apollo"
    assert data["result"]["organization"]["employee_count"] == 100

def test_enrich_cost_fallback(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    monkeypatch.setattr(
        main,
        "call_apollo",
        lambda domain, timeout_seconds=10.0: {
            "organization": {
                "name": "Fallback Company",
                "domain": domain,
                "employee_count": 100,
            }
        },
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 0.04,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["provider"] == "apollo"
    assert data["result"]["organization"]["employee_count"] == 100

from unittest.mock import patch

def test_hunter_outage():
    with patch(
    "main.call_hunter",
    side_effect=RuntimeError("Simulated Hunter outage")
    ), patch("main.get_mock_result") as mock_result:

        response = client.post(
            "/enrich",
            headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
            json={
                "domain": "stripe.com",
                "need": ["verified_email"],
                "max_cost": 1,
                "max_latency_ms": 5000
            }
        )

    assert response.status_code == 502

    data = response.json()
    assert data["reason"] == "provider_unavailable"
    mock_result.assert_not_called()

def test_live_provider_detection(monkeypatch):
    import main

    monkeypatch.setattr(main, "HUNTER_API_KEY", "hunter-test-key")
    monkeypatch.setattr(main, "APOLLO_API_KEY", None)

    assert main.is_live_provider("hunter") is True
    assert main.is_live_provider("apollo") is False
    assert main.is_live_provider("pdl") is False

    monkeypatch.setattr(main, "APOLLO_API_KEY", "apollo-test-key")

    assert main.is_live_provider("apollo") is True

def test_live_fallback_provider():
    from main import get_live_fallback_provider

    assert get_live_fallback_provider(
        "hunter", ["verified_email"]
    ) is None

    assert get_live_fallback_provider(
        "apollo", ["verified_email"]
    ) is None

    assert get_live_fallback_provider(
        "apollo", ["employee_count"]
    ) is None

def test_call_apollo_requires_api_key(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", None)

    try:
        main.call_apollo("example.com")
        assert False, "Expected ValueError"
    except ValueError as e:
        assert str(e) == "APOLLO_API_KEY is not configured"

def test_call_apollo_success(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return b'''
            {
                "organization": {
                    "name": "Example Inc",
                    "primary_domain": "example.com",
                    "website_url": "https://example.com",
                    "industry": "software",
                    "estimated_num_employees": 100,
                    "annual_revenue": 5000000,
                    "annual_revenue_printed": "$5M",
                    "city": "Louisville",
                    "state": "Kentucky",
                    "country": "United States",
                    "linkedin_url": "https://linkedin.com/company/example"
                }
            }
            '''

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        lambda request, timeout=10: FakeResponse(),
    )

    result = main.call_apollo("example.com")

    assert result["organization"]["name"] == "Example Inc"
    assert result["organization"]["domain"] == "example.com"
    assert result["organization"]["employee_count"] == 100

def test_call_apollo_http_error(monkeypatch):
    import main
    import urllib.error

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    def fake_urlopen(request_obj, timeout=10):
        raise urllib.error.HTTPError(
            url="https://api.apollo.io/api/v1/people/match",
            code=500,
            msg="Server Error",
            hdrs=None,
            fp=None,
        )

    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen)

    try:
        main.call_apollo("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "Apollo API returned HTTP 500" in str(e)

def test_call_apollo_connection_error(monkeypatch):
    import main
    import urllib.error

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    def fake_urlopen(request_obj, timeout=10):
        raise urllib.error.URLError("Connection failed")

    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen)

    try:
        main.call_apollo("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "Apollo API connection failed or timed out" in str(e)

def test_call_apollo_invalid_json(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            pass

        def read(self):
            return b"not-valid-json"

    def fake_urlopen(request_obj, timeout=10):
        return FakeResponse()

    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen)

    try:
        main.call_apollo("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "Apollo API returned an invalid response" in str(e)

def test_call_apollo_request_payload(monkeypatch):
    import main
    import urllib.parse

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return b'{"organization": null}'

    def fake_urlopen(request_obj, timeout=10):
        captured["url"] = request_obj.full_url
        captured["headers"] = dict(request_obj.header_items())
        captured["method"] = request_obj.get_method()
        return FakeResponse()

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    main.call_apollo("example.com")

    parsed = urllib.parse.urlparse(captured["url"])
    query = urllib.parse.parse_qs(parsed.query)

    assert parsed.path == "/api/v1/organizations/enrich"
    assert query["domain"] == ["example.com"]
    assert captured["method"] == "GET"
    assert captured["headers"]["X-api-key"] == "test-key"

def test_enrich_uses_live_apollo(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    called = {"apollo": False}

    def fake_call_apollo(domain, timeout_seconds=10.0):
        called["apollo"] = True
        return {
            "organization": {
                "name": "Example Inc",
                "domain": "stripe.com",
                "employee_count": 100
            }
        }

    monkeypatch.setattr(main, "call_apollo", fake_call_apollo)

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 1000
        }
    )

    assert response.status_code == 200
    assert called["apollo"] is True

    data = response.json()
    assert data["provider"] == "apollo"
    assert data["result"]["organization"]["employee_count"] == 100

def test_pdl_falls_back_to_live_apollo(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "apollo-test-key")

    def fake_apollo(domain, timeout_seconds=10.0):
        return {
            "organization": {
                "name": "Fallback Company",
                "domain": domain,
                "employee_count": 100,
            }
        }

    monkeypatch.setattr(main, "call_apollo", fake_apollo)

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 100,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["provider"] == "apollo"
    assert data["fallback_used"] is True
    assert data["result"]["organization"]["employee_count"] == 100

def test_call_pdl_success(monkeypatch):
    import main

    monkeypatch.setattr(main, "PDL_API_KEY", "test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            pass

        def read(self):
            return b'{"employee_count": 1234}'

    def fake_urlopen(request_obj, timeout=10):
        return FakeResponse()

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen
    )

    result = main.call_pdl("example.com")

    assert result["employee_count"] == 1234

def test_call_pdl_missing_key(monkeypatch):
    import main

    monkeypatch.setattr(main, "PDL_API_KEY", None)

    try:
        main.call_pdl("example.com")
        assert False, "Expected ValueError"
    except ValueError as e:
        assert "PDL_API_KEY is not configured" in str(e)

def test_call_pdl_http_error(monkeypatch):
    import main
    import urllib.error

    monkeypatch.setattr(main, "PDL_API_KEY", "test-key")

    def fake_urlopen(request_obj, timeout=10):
        raise urllib.error.HTTPError(
            url="https://example.com",
            code=500,
            msg="Server Error",
            hdrs=None,
            fp=None,
        )

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen
    )

    try:
        main.call_pdl("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "PDL API returned HTTP 500" in str(e)

def test_call_pdl_connection_error(monkeypatch):
    import main
    import urllib.error

    monkeypatch.setattr(main, "PDL_API_KEY", "test-key")

    def fake_urlopen(request_obj, timeout=10):
        raise urllib.error.URLError("connection failed")

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen
    )

    try:
        main.call_pdl("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "PDL API connection failed or timed out" in str(e)

def test_call_pdl_invalid_json(monkeypatch):
    import main

    monkeypatch.setattr(main, "PDL_API_KEY", "test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            pass

        def read(self):
            return b"not-valid-json"

    def fake_urlopen(request_obj, timeout=10):
        return FakeResponse()

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen
    )

    try:
        main.call_pdl("example.com")
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "PDL API returned an invalid response" in str(e)

def test_enrich_uses_live_pdl(monkeypatch):
    import main

    monkeypatch.setattr(main, "PDL_API_KEY", "test-key")

    called = {"pdl": False}

    def fake_call_pdl(domain, timeout_seconds=10.0):
        called["pdl"] = True
        return {
            "employee_count": 1234
        }

    monkeypatch.setattr(main, "call_pdl", fake_call_pdl)

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000
        }
    )

    assert response.status_code == 200
    assert called["pdl"] is True

    data = response.json()
    assert data["provider"] == "pdl"
    assert data["result"]["employee_count"] == 1234

def test_pdl_and_apollo_both_fail(monkeypatch):
    import main

    monkeypatch.setattr(main, "PDL_API_KEY", "pdl-test-key")
    monkeypatch.setattr(main, "APOLLO_API_KEY", "apollo-test-key")

    def fake_pdl(domain, timeout_seconds=10.0):
        raise RuntimeError("Simulated PDL outage")

    def fake_apollo(domain, timeout_seconds=10.0):
        raise RuntimeError("Simulated Apollo outage")

    monkeypatch.setattr(main, "call_pdl", fake_pdl)
    monkeypatch.setattr(main, "call_apollo", fake_apollo)

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "stripe.com",
            "need": ["employee_count"],
            "max_cost": 100,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 502

    data = response.json()

    assert data["status"] == "error"
    assert data["reason"] == "provider_unavailable"

    saved = main.conn.execute(
        "SELECT status, reason, provider, fallback_used FROM requests WHERE domain = 'stripe.com' AND provider = 'apollo' AND status = 'error' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()

    assert saved == ("error", "provider_unavailable", "apollo", 1)

def test_pdl_missing_api_key(monkeypatch):
    import main
    import pytest

    monkeypatch.setattr(main, "PDL_API_KEY", "")

    with pytest.raises(ValueError, match="PDL_API_KEY is not configured"):
        main.call_pdl("stripe.com")

def test_pdl_successful_response(monkeypatch):
    import main
    import io
    import json

    monkeypatch.setattr(main, "PDL_API_KEY", "fake-test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self):
            return json.dumps({
                "employee_count": 1234
            }).encode("utf-8")

    def fake_urlopen(request, timeout=10):
        return FakeResponse()

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen
    )

    result = main.call_pdl("stripe.com")

    assert result == {"employee_count": 1234}

def test_pdl_invalid_json_response(monkeypatch):
    import main
    import pytest

    monkeypatch.setattr(main, "PDL_API_KEY", "fake-test-key")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self):
            return b"invalid json"

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        lambda request, timeout=10: FakeResponse()
    )

    with pytest.raises(
        RuntimeError,
        match="PDL API returned an invalid response"
    ):
        main.call_pdl("stripe.com")

def test_customer_api_key_authentication():
    import main

    customer = main.create_customer("Customer Auth Test")

    try:
        auth = main.verify_api_key(customer["api_key"])

        assert auth["type"] == "customer"
        assert auth["customer_id"] == customer["customer_id"]
        assert auth["name"] == "Customer Auth Test"
        assert auth["monthly_limit"] == 1000
    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()


def test_invalid_customer_api_key_rejected():
    import main

    with pytest.raises(HTTPException) as exc_info:
        main.verify_api_key("definitely-not-a-valid-key")

    assert exc_info.value.status_code == 401


def test_inactive_customer_api_key_rejected():
    import main

    customer = main.create_customer("Inactive Customer")

    try:
        main.cursor.execute(
            "UPDATE customers SET active = 0 WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()

        with pytest.raises(HTTPException) as exc_info:
            main.verify_api_key(customer["api_key"])

        assert exc_info.value.status_code == 401
    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()


def test_system_api_key_still_works(monkeypatch):
    import main

    monkeypatch.setattr(main, "ROUTER_API_KEY", "system-test-key")

    auth = main.verify_api_key("system-test-key")

    assert auth["type"] == "system"
    assert auth["customer_id"] is None
    assert auth["name"] == "system"

def test_customer_usage_limit_enforced():
    import main

    customer = main.create_customer("Usage Limit Test", monthly_limit=2)
    customer_id = customer["customer_id"]

    try:
        assert main.consume_customer_usage(customer_id, 2) == 1
        assert main.consume_customer_usage(customer_id, 2) == 2

        with pytest.raises(HTTPException) as exc_info:
            main.consume_customer_usage(customer_id, 2)

        assert exc_info.value.status_code == 429
        assert main.get_customer_usage(customer_id) == 2
    finally:
        main.cursor.execute(
            "DELETE FROM customer_usage WHERE customer_id = ?",
            (customer_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_customer_usage_isolated_between_customers():
    import main

    customer_a = main.create_customer("Usage Customer A", monthly_limit=2)
    customer_b = main.create_customer("Usage Customer B", monthly_limit=2)

    try:
        main.consume_customer_usage(customer_a["customer_id"], 2)

        assert main.get_customer_usage(customer_a["customer_id"]) == 1
        assert main.get_customer_usage(customer_b["customer_id"]) == 0
    finally:
        for customer_id in (
            customer_a["customer_id"],
            customer_b["customer_id"],
        ):
            main.cursor.execute(
                "DELETE FROM customer_usage WHERE customer_id = ?",
                (customer_id,),
            )
            main.cursor.execute(
                "DELETE FROM customers WHERE customer_id = ?",
                (customer_id,),
            )

        main.conn.commit()

def test_enrich_customer_quota_returns_429(monkeypatch):
    import main

    customer = main.create_customer("Quota Endpoint Test", monthly_limit=1)

    try:
        monkeypatch.setattr(main, "provider_supports", lambda provider, need: True)
        monkeypatch.setattr(main, "choose_provider", lambda need: "hunter")
        monkeypatch.setattr(
            main,
            "call_hunter",
            lambda domain, timeout_seconds=10.0: {"data": {"domain": domain}},
        )

        headers = {"x-api-key": customer["api_key"]}
        payload = {
            "domain": "stripe.com",
            "need": ["verified_email"],
        }

        first = client.post("/enrich", json=payload, headers=headers)
        second = client.post("/enrich", json=payload, headers=headers)

        assert first.status_code != 429
        assert second.status_code == 429
    finally:
        main.cursor.execute(
            "DELETE FROM customer_usage WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()

def test_system_api_key_not_subject_to_customer_quota(monkeypatch):
    import main

    monkeypatch.setattr(main, "ROUTER_API_KEY", "system-unlimited-test-key")
    monkeypatch.setattr(main, "provider_supports", lambda provider, need: True)
    monkeypatch.setattr(main, "choose_provider", lambda need: "hunter")
    monkeypatch.setattr(
        main,
        "call_hunter",
        lambda domain, timeout_seconds=10.0: {"data": {"domain": domain}},
    )

    headers = {"x-api-key": "system-unlimited-test-key"}
    payload = {
        "domain": "stripe.com",
        "need": ["verified_email"],
    }

    first = client.post("/enrich", json=payload, headers=headers)
    second = client.post("/enrich", json=payload, headers=headers)
    third = client.post("/enrich", json=payload, headers=headers)

    assert first.status_code != 429
    assert second.status_code != 429
    assert third.status_code != 429

def test_apollo_live_response_mapping(monkeypatch):
    import io
    import json
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")

    payload = {
        "organization": {
            "name": "Example Inc",
            "primary_domain": "example.com",
            "estimated_num_employees": 125,
        }
    }

    def fake_urlopen(*args, **kwargs):
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    result = main.call_apollo("example.com")

    assert result["organization"]["name"] == "Example Inc"
    assert result["organization"]["employee_count"] == 125

def test_apollo_missing_organization_returns_502(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")
    monkeypatch.setattr(main, "choose_provider", lambda need: "apollo")
    monkeypatch.setattr(
        main,
        "call_apollo",
        lambda domain, timeout_seconds=10.0: {"organization": None},
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "example.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 502

def test_apollo_missing_employee_count_returns_502(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")
    monkeypatch.setattr(main, "choose_provider", lambda need: "apollo")
    monkeypatch.setattr(
        main,
        "call_apollo",
        lambda domain, timeout_seconds=10.0: {
            "organization": {
                "name": "Example Inc",
                "employee_count": None,
            }
        },
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "example.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 502


def test_apollo_live_routing_success(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")
    monkeypatch.setattr(
        main, "choose_provider", lambda need: "apollo"
    )
    monkeypatch.setattr(
        main,
        "call_apollo",
        lambda domain, timeout_seconds=10.0: {
            "organization": {
                "name": "Example Inc",
                "employee_count": 125,
            }
        },
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "example.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 200

    data = response.json()
    assert data["provider"] == "apollo"
    assert data["status"] == "success"
    assert data["result"]["organization"]["employee_count"] == 125


def test_apollo_outage_never_uses_mock(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")
    monkeypatch.setattr(
        main, "choose_provider", lambda need: "apollo"
    )

    def failing_apollo(domain, timeout_seconds=10.0):
        raise RuntimeError("Simulated Apollo outage")

    monkeypatch.setattr(main, "call_apollo", failing_apollo)

    mock_called = {"value": False}

    def fake_mock(provider, need):
        mock_called["value"] = True
        return {"mock": True}

    monkeypatch.setattr(main, "get_mock_result", fake_mock)

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "example.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 502
    assert mock_called["value"] is False


def test_no_incompatible_live_fallback(monkeypatch):
    import main

    monkeypatch.setattr(main, "HUNTER_API_KEY", "test-key")
    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-key")
    monkeypatch.setattr(main, "PDL_API_KEY", "")

    assert main.get_live_fallback_provider(
        "hunter", ["verified_email"]
    ) is None

    assert main.get_live_fallback_provider(
        "apollo", ["employee_count"]
    ) is None


def test_customer_request_history_isolation():
    import main

    customer_a = main.create_customer("History Test A")
    customer_b = main.create_customer("History Test B")

    try:
        request_id = "isolation-test-" + customer_a["customer_id"]

        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer_a["customer_id"],
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "success",
            "created_at": "2026-11-03T12:00:00",
        })

        headers_a = {"x-api-key": customer_a["api_key"]}
        headers_b = {"x-api-key": customer_b["api_key"]}

        own = client.get(f"/requests/{request_id}", headers=headers_a)
        other = client.get(f"/requests/{request_id}", headers=headers_b)
        history_a = client.get("/requests?limit=100", headers=headers_a)
        history_b = client.get("/requests?limit=100", headers=headers_b)

        assert own.status_code == 200
        assert other.status_code == 404
        assert history_a.status_code == 200
        assert history_b.status_code == 200
        assert request_id in [r["request_id"] for r in history_a.json()]
        assert request_id not in [r["request_id"] for r in history_b.json()]

    finally:
        main.cursor.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id IN (?, ?)",
            (customer_a["customer_id"], customer_b["customer_id"]),
        )
        main.conn.commit()


def test_system_can_access_customer_request(monkeypatch):
    import main

    monkeypatch.setattr(main, "ROUTER_API_KEY", "system-test-key")

    customer = main.create_customer("System Access Test")
    request_id = "system-test-" + customer["customer_id"]

    try:
        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer["customer_id"],
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "success",
            "created_at": "2026-11-03T12:00:00",
        })

        response = client.get(
            f"/requests/{request_id}",
            headers={"x-api-key": "system-test-key"},
        )

        assert response.status_code == 200
        assert response.json()["request_id"] == request_id

    finally:
        main.cursor.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()


def test_customer_cannot_access_unowned_request():
    import main
    import uuid

    customer = main.create_customer("Unowned History Test")
    request_id = "unowned-test-" + str(uuid.uuid4())

    try:
        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": None,
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "success",
            "created_at": "2026-11-03T12:00:00",
        })

        headers = {"x-api-key": customer["api_key"]}

        detail = client.get(f"/requests/{request_id}", headers=headers)
        history = client.get("/requests?limit=100", headers=headers)

        assert detail.status_code == 404
        assert history.status_code == 200
        assert request_id not in [
            item["request_id"] for item in history.json()
        ]

    finally:
        main.cursor.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()


def test_customer_api_key_rotation():
    import main
    import pytest
    from fastapi import HTTPException

    customer = main.create_customer(
        "Rotation Security Test",
        monthly_limit=25,
    )
    customer_id = customer["customer_id"]
    old_key = customer["api_key"]

    try:
        rotated = main.rotate_customer_api_key(customer_id)
        new_key = rotated["api_key"]

        assert new_key != old_key
        assert rotated["customer_id"] == customer_id

        with pytest.raises(HTTPException) as exc:
            main.verify_api_key(old_key)

        assert exc.value.status_code == 401

        auth = main.verify_api_key(new_key)
        assert auth["type"] == "customer"
        assert auth["customer_id"] == customer_id
        assert auth["monthly_limit"] == 25

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_api_key_rotation_rejects_inactive_customer():
    import main
    import pytest

    customer = main.create_customer("Inactive Rotation Test")
    customer_id = customer["customer_id"]

    try:
        main.cursor.execute(
            "UPDATE customers SET active = 0 WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

        with pytest.raises(ValueError, match="Active customer not found"):
            main.rotate_customer_api_key(customer_id)

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_api_key_rotation_rejects_unknown_customer():
    import main
    import pytest
    import uuid

    nonexistent_id = str(uuid.uuid4())

    with pytest.raises(ValueError, match="Active customer not found"):
        main.rotate_customer_api_key(nonexistent_id)


def test_api_key_rotation_preserves_usage_and_history():
    import main
    import uuid

    customer = main.create_customer(
        "Rotation Preservation Test",
        monthly_limit=25,
    )
    customer_id = customer["customer_id"]
    request_id = "rotation-history-" + str(uuid.uuid4())

    try:
        assert main.consume_customer_usage(customer_id, 25) == 1

        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer_id,
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "success",
            "created_at": "2026-11-03T12:00:00",
        })

        new_key = main.rotate_customer_api_key(customer_id)["api_key"]

        assert main.get_customer_usage(customer_id) == 1

        response = client.get(
            f"/requests/{request_id}",
            headers={"x-api-key": new_key},
        )

        assert response.status_code == 200
        assert response.json()["request_id"] == request_id

    finally:
        main.cursor.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.cursor.execute(
            "DELETE FROM customer_usage WHERE customer_id = ?",
            (customer_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_customer_cannot_use_admin_rotation_endpoint():
    import main

    customer = main.create_customer("Admin Security Test")

    try:
        response = client.post(
            f"/admin/customers/{customer['customer_id']}/rotate-key",
            headers={"x-api-key": customer["api_key"]},
        )

        assert response.status_code == 403

        # Unauthorized attempts must not invalidate the key.
        auth = main.verify_api_key(customer["api_key"])
        assert auth["customer_id"] == customer["customer_id"]

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()


def test_admin_can_rotate_customer_key(monkeypatch):
    import main
    import pytest
    from fastapi import HTTPException

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "rotation-admin-test-key"
    )

    customer = main.create_customer("Admin Rotation Test")
    customer_id = customer["customer_id"]
    old_key = customer["api_key"]

    try:
        response = client.post(
            f"/admin/customers/{customer_id}/rotate-key",
            headers={"x-api-key": "rotation-admin-test-key"},
        )

        assert response.status_code == 200

        data = response.json()
        assert data["customer_id"] == customer_id
        assert data["api_key"] != old_key

        with pytest.raises(HTTPException) as exc:
            main.verify_api_key(old_key)

        assert exc.value.status_code == 401

        auth = main.verify_api_key(data["api_key"])
        assert auth["customer_id"] == customer_id

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_admin_rotation_rejects_missing_and_inactive(monkeypatch):
    import main
    import uuid

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "rotation-admin-error-test-key"
    )

    headers = {"x-api-key": "rotation-admin-error-test-key"}
    missing_id = str(uuid.uuid4())

    missing = client.post(
        f"/admin/customers/{missing_id}/rotate-key",
        headers=headers,
    )
    assert missing.status_code == 404

    customer = main.create_customer("Inactive Admin Rotation Test")
    customer_id = customer["customer_id"]

    try:
        main.cursor.execute(
            "UPDATE customers SET active = 0 WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

        inactive = client.post(
            f"/admin/customers/{customer_id}/rotate-key",
            headers=headers,
        )
        assert inactive.status_code == 404

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_admin_rotation_response_disables_caching(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "cache-security-test-key"
    )

    customer = main.create_customer("Cache Security Test")
    customer_id = customer["customer_id"]

    try:
        response = client.post(
            f"/admin/customers/{customer_id}/rotate-key",
            headers={"x-api-key": "cache-security-test-key"},
        )

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["pragma"] == "no-cache"
        assert "api_key" in response.json()

    finally:
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_admin_rotation_creates_safe_audit_log(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "audit-admin-test-key"
    )

    customer = main.create_customer("Audit Security Test")
    customer_id = customer["customer_id"]

    try:
        response = client.post(
            f"/admin/customers/{customer_id}/rotate-key",
            headers={"x-api-key": "audit-admin-test-key"},
        )

        assert response.status_code == 200
        new_key = response.json()["api_key"]

        rows = main.conn.execute(
            """
            SELECT action, customer_id, actor, created_at
            FROM admin_audit_logs
            WHERE customer_id = ?
            """,
            (customer_id,),
        ).fetchall()

        assert len(rows) == 1
        assert rows[0][0] == "customer_api_key_rotated"
        assert rows[0][1] == customer_id
        assert rows[0][2] == "system"
        assert rows[0][3]

        assert new_key not in repr(rows)
        assert customer["api_key"] not in repr(rows)

    finally:
        main.conn.execute(
            "DELETE FROM admin_audit_logs WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()


def test_admin_rotation_rolls_back_when_audit_fails(monkeypatch):
    import sqlite3
    import main

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "rollback-admin-test-key"
    )

    customer = main.create_customer("Rollback Security Test")
    customer_id = customer["customer_id"]
    old_key = customer["api_key"]

    try:
        old_hash = main.conn.execute(
            "SELECT api_key_hash FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]

        # Force the audit insert to fail without changing the schema.
        main.conn.execute("""
            CREATE TRIGGER fail_rotation_audit
            BEFORE INSERT ON admin_audit_logs
            BEGIN
                SELECT RAISE(FAIL, 'simulated audit failure');
            END;
        """)
        main.conn.commit()

        try:
            with pytest.raises(sqlite3.DatabaseError):
                client.post(
                    f"/admin/customers/{customer_id}/rotate-key",
                    headers={"x-api-key": "rollback-admin-test-key"},
                )
        finally:
            main.conn.execute(
                "DROP TRIGGER IF EXISTS fail_rotation_audit"
            )
            main.conn.commit()

        current_hash = main.conn.execute(
            "SELECT api_key_hash FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]

        assert current_hash == old_hash
        assert main.verify_api_key(old_key)["customer_id"] == customer_id

        audit_count = main.conn.execute(
            "SELECT COUNT(*) FROM admin_audit_logs WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]

        assert audit_count == 0

    finally:
        main.conn.execute(
            "DROP TRIGGER IF EXISTS fail_rotation_audit"
        )
        main.conn.execute(
            "DELETE FROM admin_audit_logs WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

def test_sqlite_connection_uses_explicit_path(tmp_path):
    from database import get_sqlite_connection

    db_file = tmp_path / "agent_router_test.db"
    connection = get_sqlite_connection(str(db_file))

    try:
        result = connection.execute("SELECT 1").fetchone()

        assert result[0] == 1
        assert db_file.exists()
    finally:
        connection.close()

def test_apollo_fallback_selects_live_pdl(monkeypatch):
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-apollo-key")
    monkeypatch.setattr(main, "PDL_API_KEY", "test-pdl-key")

    fallback = main.get_live_fallback_provider(
        "apollo",
        ["employee_count"],
    )

    assert fallback == "pdl"

def test_apollo_outage_recovers_with_live_pdl(monkeypatch):
    import os
    import main

    monkeypatch.setattr(main, "APOLLO_API_KEY", "test-apollo-key")
    monkeypatch.setattr(main, "PDL_API_KEY", "test-pdl-key")
    monkeypatch.setattr(
        main,
        "choose_provider",
        lambda need: "apollo",
    )

    calls = []

    def fake_live_provider(provider, domain):
        calls.append(provider)

        if provider == "apollo":
            raise RuntimeError("Simulated Apollo outage")

        if provider == "pdl":
            return {"employee_count": 125}

        raise AssertionError("Unexpected provider")

    monkeypatch.setattr(
        main,
        "execute_live_provider",
        fake_live_provider,
    )

    response = client.post(
        "/enrich",
        headers={"x-api-key": os.getenv("ROUTER_API_KEY")},
        json={
            "domain": "example.com",
            "need": ["employee_count"],
            "max_cost": 1,
            "max_latency_ms": 5000,
        },
    )

    assert response.status_code == 200
    assert calls == ["apollo", "pdl"]

    data = response.json()
    assert data["provider"] == "pdl"
    assert data["original_provider"] == "apollo"
    assert data["fallback_used"] is True
    assert data["result"]["employee_count"] == 125

def test_request_migration_preserves_existing_data(tmp_path):
    from database import (
        get_sqlite_connection,
        ensure_request_columns,
    )

    db_file = tmp_path / "migration_test.db"
    connection = get_sqlite_connection(str(db_file))

    try:
        connection.execute(
            "CREATE TABLE requests (request_id TEXT PRIMARY KEY)"
        )
        connection.execute(
            "INSERT INTO requests (request_id) VALUES (?)",
            ("existing-request-001",),
        )
        connection.commit()

        ensure_request_columns(connection)
        ensure_request_columns(connection)

        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(requests)")
        }

        record = connection.execute(
            "SELECT request_id FROM requests WHERE request_id = ?",
            ("existing-request-001",),
        ).fetchone()

        assert {"created_at", "customer_id"}.issubset(columns)
        assert record == ("existing-request-001",)

    finally:
        connection.close()

def test_request_update_preserves_customer_ownership():
    import uuid
    import main

    customer = main.create_customer("Upsert Ownership Test")
    request_id = "upsert-test-" + uuid.uuid4().hex

    try:
        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer["customer_id"],
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "pending",
            "created_at": "2026-11-16T12:00:00",
        })

        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer["customer_id"],
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "success",
            "result": {"employee_count": 125},
            "created_at": "2026-11-16T12:00:00",
        })

        row = main.conn.execute(
            """
            SELECT customer_id, status, COUNT(*)
            FROM requests
            WHERE request_id = ?
            """,
            (request_id,),
        ).fetchone()

        assert row == (customer["customer_id"], "success", 1)

    finally:
        main.conn.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.conn.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer["customer_id"],),
        )
        main.conn.commit()

def test_request_upsert_cannot_change_customer_owner():
    import uuid
    import main

    customer_a = main.create_customer("Upsert Owner A")
    customer_b = main.create_customer("Upsert Owner B")
    request_id = "ownership-" + uuid.uuid4().hex

    try:
        main.save_request_to_db({
            "request_id": request_id,
            "customer_id": customer_a["customer_id"],
            "domain": "example.com",
            "need": ["employee_count"],
            "status": "pending",
        })

        try:
            main.save_request_to_db({
                "request_id": request_id,
                "customer_id": customer_b["customer_id"],
                "domain": "example.com",
                "need": ["employee_count"],
                "status": "success",
            })
        except ValueError:
            pass

        row = main.conn.execute(
            "SELECT customer_id FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()

        assert row == (customer_a["customer_id"],)

    finally:
        main.conn.execute(
            "DELETE FROM requests WHERE request_id = ?",
            (request_id,),
        )
        main.conn.execute(
            "DELETE FROM customers WHERE customer_id IN (?, ?)",
            (customer_a["customer_id"], customer_b["customer_id"]),
        )
        main.conn.commit()

def test_postgres_requires_database_url(monkeypatch):
    import pytest
    from postgres_database import get_postgres_connection

    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(
        ValueError,
        match="DATABASE_URL is required for PostgreSQL",
    ):
        get_postgres_connection()

def test_postgres_connection_uses_database_url(monkeypatch):
    import psycopg
    from postgres_database import get_postgres_connection

    database_url = "postgresql://test:test@localhost:5432/testdb"
    fake_connection = object()
    captured = {}

    def fake_connect(url, **kwargs):
        captured["url"] = url
        captured["connect_timeout"] = kwargs.get("connect_timeout")
        return fake_connection

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr(psycopg, "connect", fake_connect)

    connection = get_postgres_connection()

    assert captured["url"] == database_url
    assert connection is fake_connection

def test_database_engine_defaults_to_sqlite(monkeypatch):
    import os
    import subprocess
    import sys

    monkeypatch.delenv("AGENT_ROUTER_DB_ENGINE", raising=False)

    result = subprocess.run(
        [sys.executable, "-c", "import main; print(main.DB_ENGINE)"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "sqlite"

def test_database_engine_selects_postgres(monkeypatch):
    import os
    import subprocess
    import sys

    monkeypatch.setenv("AGENT_ROUTER_DB_ENGINE", "postgres")

    result = subprocess.run(
        [sys.executable, "-c", "import main; print(main.DB_ENGINE)"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "postgres"

def test_postgres_sql_converts_placeholders():
    from postgres_database import postgres_sql

    sql = "SELECT * FROM customers WHERE customer_id = ? AND active = ?"

    result = postgres_sql(sql)

    assert result == (
        "SELECT * FROM customers "
        "WHERE customer_id = %s AND active = %s"
    )

def test_postgres_sql_preserves_literal_question_marks():
    from postgres_database import postgres_sql

    sql = "SELECT 'Ready?' AS message WHERE customer_id = ?"

    assert postgres_sql(sql) == (
        "SELECT 'Ready?' AS message WHERE customer_id = %s"
    )

def test_postgres_table_exists():
    from unittest.mock import MagicMock
    from postgres_database import postgres_table_exists

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = (True,)

    result = postgres_table_exists(connection, "customers")

    assert result is True
    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args
    assert "information_schema.tables" in sql
    assert parameters == ("customers",)

def test_create_postgres_customer():
    from unittest.mock import MagicMock
    from postgres_database import create_postgres_customer

    connection = MagicMock()

    create_postgres_customer(
        connection,
        customer_id="test-customer-123",
        name="Test Customer",
        api_key_hash="test-hash",
        created_at="2026-11-17T12:00:00",
        monthly_limit=500,
    )

    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args

    assert "INSERT INTO customers" in sql
    assert "%s" in sql
    assert parameters == (
        "test-customer-123",
        "Test Customer",
        "test-hash",
        500,
        "2026-11-17T12:00:00",
    )

def test_create_customer_uses_postgres_when_selected(monkeypatch):
    from unittest.mock import MagicMock
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_insert = MagicMock()

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "create_postgres_customer", fake_insert
    )

    customer = main.create_customer("Postgres Branch Test")

    fake_connection.assert_called_once()
    fake_insert.assert_called_once()

    assert fake_insert.call_args.kwargs["customer_id"] == customer["customer_id"]
    assert fake_insert.call_args.kwargs["name"] == "Postgres Branch Test"
    assert fake_insert.call_args.kwargs["api_key_hash"] == main.hash_api_key(
        customer["api_key"]
    )
    assert customer["monthly_limit"] == 1000

def test_postgres_customer_lookup_by_api_key_hash():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_customer_by_api_key_hash

    connection = MagicMock()
    expected_customer = ("customer-123", "Test Customer", 1000, 1)

    connection.execute.return_value.fetchone.return_value = expected_customer

    result = get_postgres_customer_by_api_key_hash(
        connection,
        "hashed-api-key-123",
    )

    assert result == expected_customer
    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args

    assert "FROM customers" in sql
    assert "WHERE api_key_hash = %s" in sql
    assert parameters == ("hashed-api-key-123",)

def test_postgres_customer_authentication(monkeypatch):
    from unittest.mock import MagicMock
    import main

    api_key = "postgres-test-api-key"
    customer_id = "postgres-test-customer"

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_lookup = MagicMock(
        return_value=(customer_id, "Postgres Customer", 500, 1)
    )

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(main, "ROUTER_API_KEY", None)
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "get_postgres_customer_by_api_key_hash", fake_lookup
    )

    auth = main.verify_api_key(api_key)

    assert auth["type"] == "customer"
    assert auth["customer_id"] == customer_id
    assert auth["name"] == "Postgres Customer"
    assert auth["monthly_limit"] == 500

    fake_lookup.assert_called_once_with(
        pg_conn, main.hash_api_key(api_key)
    )

def test_postgres_rejects_invalid_customer_api_key(monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    import pytest
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_lookup = MagicMock(return_value=None)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(main, "ROUTER_API_KEY", None)
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "get_postgres_customer_by_api_key_hash", fake_lookup
    )

    with pytest.raises(HTTPException) as exc_info:
        main.verify_api_key("invalid-postgres-key")

    assert exc_info.value.status_code == 401

    fake_lookup.assert_called_once_with(
        pg_conn, main.hash_api_key("invalid-postgres-key")
    )

def test_postgres_rejects_inactive_customer_api_key(monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    import pytest
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_lookup = MagicMock(
        return_value=("customer-123", "Inactive Customer", 1000, 0)
    )

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(main, "ROUTER_API_KEY", None)
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "get_postgres_customer_by_api_key_hash", fake_lookup
    )

    with pytest.raises(HTTPException) as exc_info:
        main.verify_api_key("inactive-postgres-key")

    assert exc_info.value.status_code == 401

    fake_lookup.assert_called_once_with(
        pg_conn, main.hash_api_key("inactive-postgres-key")
    )

def test_postgres_customer_usage_lookup():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_customer_usage

    connection = MagicMock()

    connection.execute.return_value.fetchone.return_value = (7,)

    result = get_postgres_customer_usage(
        connection, "customer-123", "2026-11"
    )

    assert result == 7

    sql, parameters = connection.execute.call_args.args
    assert "FROM customer_usage" in sql
    assert parameters == ("customer-123", "2026-11")

    connection.execute.return_value.fetchone.return_value = None

    assert get_postgres_customer_usage(
        connection, "customer-123", "2026-12"
    ) == 0

def test_postgres_atomic_quota_increment():
    from unittest.mock import MagicMock
    from postgres_database import consume_postgres_customer_usage

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = (3,)

    result = consume_postgres_customer_usage(
        connection,
        customer_id="customer-123",
        period="2026-11",
        monthly_limit=10,
    )

    assert result == 3

    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args

    assert "ON CONFLICT" in sql
    assert "RETURNING request_count" in sql
    assert parameters == ("customer-123", "2026-11", 10)

def test_postgres_atomic_quota_exhausted():
    from unittest.mock import MagicMock
    from postgres_database import consume_postgres_customer_usage

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = None

    result = consume_postgres_customer_usage(
        connection,
        customer_id="customer-123",
        period="2026-11",
        monthly_limit=10,
    )

    assert result is None
    connection.execute.assert_called_once()

def test_postgres_quota_rejects_nonpositive_limits():
    from unittest.mock import MagicMock
    from postgres_database import consume_postgres_customer_usage

    connection = MagicMock()

    assert consume_postgres_customer_usage(
        connection, "customer-123", "2026-11", 0
    ) is None

    assert consume_postgres_customer_usage(
        connection, "customer-123", "2026-11", -1
    ) is None

    connection.execute.assert_not_called()

def test_postgres_quota_concurrent_requests():
    import os
    import uuid
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from datetime import datetime, timezone

    import pytest
    from psycopg.conninfo import conninfo_to_dict
    from postgres_database import (
        get_postgres_connection,
        create_postgres_customer,
        consume_postgres_customer_usage,
    )

    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        pytest.skip("Requires explicit PostgreSQL integration testing")

    config = conninfo_to_dict(os.environ["DATABASE_URL"])

    if config.get("host") not in (
        "localhost", "127.0.0.1", "::1"
    ):
        pytest.fail("Unsafe database host")

    if config.get("hostaddr") not in ("127.0.0.1", "::1"):
        pytest.fail("Explicit loopback address required")

    if config.get("dbname") != "agent_router_fresh_test":
        pytest.fail("Unsafe database target")

    @contextmanager
    def verified_test_connection():
        with get_postgres_connection() as connection:
            database = connection.execute(
                "SELECT current_database()"
            ).fetchone()[0]

            if database != "agent_router_fresh_test":
                pytest.fail("Incorrect integration database")

            yield connection

    customer_id = str(uuid.uuid4())
    period = datetime.now(timezone.utc).strftime("%Y-%m")

    def consume():
        with verified_test_connection() as connection:
            return consume_postgres_customer_usage(
                connection, customer_id, period, 2
            )

    with verified_test_connection() as connection:
        create_postgres_customer(
            connection,
            customer_id=customer_id,
            name="Concurrency Test",
            api_key_hash="test-" + customer_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            monthly_limit=2,
        )

    try:
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(lambda _: consume(), range(5)))

        assert sorted(
            value for value in results if value is not None
        ) == [1, 2]
        assert results.count(None) == 3

    finally:
        with verified_test_connection() as connection:
            connection.execute(
                "DELETE FROM customer_usage WHERE customer_id = %s",
                (customer_id,),
            )
            connection.execute(
                "DELETE FROM customers WHERE customer_id = %s",
                (customer_id,),
            )

def test_get_customer_usage_uses_postgres(monkeypatch):
    from unittest.mock import MagicMock
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_usage = MagicMock(return_value=7)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "get_postgres_customer_usage", fake_usage
    )
    monkeypatch.setattr(
        main, "current_usage_period", lambda: "2026-11"
    )

    result = main.get_customer_usage("customer-123")

    assert result == 7
    fake_connection.assert_called_once()
    fake_usage.assert_called_once_with(
        pg_conn, "customer-123", "2026-11"
    )

def test_consume_customer_usage_uses_postgres(monkeypatch):
    from unittest.mock import MagicMock
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_consume = MagicMock(return_value=3)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "consume_postgres_customer_usage", fake_consume
    )
    monkeypatch.setattr(
        main, "current_usage_period", lambda: "2026-11"
    )

    result = main.consume_customer_usage("customer-123", 10)

    assert result == 3
    fake_connection.assert_called_once()
    fake_consume.assert_called_once_with(
        pg_conn, "customer-123", "2026-11", 10
    )

def test_consume_customer_usage_postgres_quota_exhausted(monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    import pytest
    import main

    pg_conn = MagicMock()
    pg_context = MagicMock()
    pg_context.__enter__.return_value = pg_conn

    fake_connection = MagicMock(return_value=pg_context)
    fake_consume = MagicMock(return_value=None)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "get_postgres_connection", fake_connection
    )
    monkeypatch.setattr(
        main, "consume_postgres_customer_usage", fake_consume
    )
    monkeypatch.setattr(
        main, "current_usage_period", lambda: "2026-11"
    )

    with pytest.raises(HTTPException) as exc_info:
        main.consume_customer_usage("customer-123", 10)

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail == "Monthly usage limit reached"

    fake_consume.assert_called_once_with(
        pg_conn, "customer-123", "2026-11", 10
    )

def test_rotate_postgres_customer_api_key():
    from unittest.mock import MagicMock
    from postgres_database import rotate_postgres_customer_api_key

    connection = MagicMock()
    connection.execute.return_value.rowcount = 1

    rotate_postgres_customer_api_key(
        connection,
        "customer-123",
        "new-hashed-api-key",
    )

    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args

    assert "UPDATE customers" in sql
    assert "active = 1" in sql
    assert parameters == (
        "new-hashed-api-key",
        "customer-123",
    )

    connection.commit.assert_not_called()

def test_rotate_postgres_customer_api_key_rejects_missing_or_inactive():
    from unittest.mock import MagicMock
    import pytest
    from postgres_database import rotate_postgres_customer_api_key

    connection = MagicMock()
    connection.execute.return_value.rowcount = 0

    with pytest.raises(
        ValueError, match="Active customer not found"
    ):
        rotate_postgres_customer_api_key(
            connection,
            "inactive-or-missing-customer",
            "new-hashed-api-key",
        )

    connection.commit.assert_not_called()

def test_insert_postgres_admin_audit_log():
    from unittest.mock import MagicMock
    from postgres_database import insert_postgres_admin_audit_log

    connection = MagicMock()

    insert_postgres_admin_audit_log(
        connection,
        action="customer_api_key_rotated",
        customer_id="customer-123",
        actor="system",
    )

    connection.execute.assert_called_once()

    sql, parameters = connection.execute.call_args.args

    assert "INSERT INTO admin_audit_logs" in sql
    assert parameters == (
        "customer_api_key_rotated",
        "customer-123",
        "system",
    )

    connection.commit.assert_not_called()
    connection.rollback.assert_not_called()

def test_admin_postgres_rotation_creates_audit_log(monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import Response
    import main

    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.rowcount = 1

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        lambda: connection,
    )

    response = Response()

    result = main.admin_rotate_customer_key(
        customer_id="customer-123",
        response=response,
        auth={"type": "system"},
    )

    assert result["customer_id"] == "customer-123"
    assert result["api_key"]

    calls = connection.execute.call_args_list
    assert len(calls) == 2

    update_sql, update_params = calls[0].args
    audit_sql, audit_params = calls[1].args

    assert "UPDATE customers" in update_sql
    assert update_params == (
        main.hash_api_key(result["api_key"]),
        "customer-123",
    )

    assert "INSERT INTO admin_audit_logs" in audit_sql
    assert audit_params == (
        "customer_api_key_rotated",
        "customer-123",
        "system",
    )

    assert response.headers["Cache-Control"] == "no-store"

    connection.__exit__.assert_called_once_with(
        None, None, None
    )

def test_admin_postgres_rotation_rolls_back_when_audit_fails(
    monkeypatch,
):
    from unittest.mock import MagicMock
    from fastapi import Response
    import pytest
    import main

    connection = MagicMock()
    connection.__enter__.return_value = connection

    update_result = MagicMock()
    update_result.rowcount = 1

    connection.execute.side_effect = [
        update_result,
        RuntimeError("Audit insert failed"),
    ]

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        lambda: connection,
    )

    with pytest.raises(
        RuntimeError, match="Audit insert failed"
    ):
        main.admin_rotate_customer_key(
            customer_id="customer-123",
            response=Response(),
            auth={"type": "system"},
        )

    assert connection.execute.call_count == 2

    connection.__exit__.assert_called_once()

    exception_type, exception, traceback = (
        connection.__exit__.call_args.args
    )

    assert exception_type is RuntimeError
    assert str(exception) == "Audit insert failed"

    connection.commit.assert_not_called()

def test_admin_postgres_rotation_rejects_missing_customer(
    monkeypatch,
):
    from unittest.mock import MagicMock
    from fastapi import Response, HTTPException
    import pytest
    import main

    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.rowcount = 0

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        lambda: connection,
    )

    with pytest.raises(HTTPException) as exc:
        main.admin_rotate_customer_key(
            customer_id="missing-customer",
            response=Response(),
            auth={"type": "system"},
        )

    assert exc.value.status_code == 404
    assert exc.value.detail == "Active customer not found"

    connection.execute.assert_called_once()
    connection.commit.assert_not_called()

    connection.__exit__.assert_called_once()
    assert connection.__exit__.call_args.args[0] is ValueError

def test_save_postgres_request():
    from unittest.mock import MagicMock
    from postgres_database import save_postgres_request
    import json

    connection = MagicMock()
    connection.execute.return_value.rowcount = 1

    entry = {
        "request_id": "test-request-001",
        "customer_id": "customer-001",
        "domain": "example.com",
        "need": ["employee_count"],
        "status": "success",
        "provider": "apollo",
        "fallback_used": False,
        "actual_provider_latency_ms": 350,
        "result": {"employee_count": 100},
        "created_at": "2026-11-25T20:00:00+00:00",
    }

    save_postgres_request(connection, entry)

    sql, params = connection.execute.call_args.args

    assert "ON CONFLICT" in sql
    assert "IS NOT DISTINCT FROM" in sql
    assert len(params) == 17
    assert sql.count("%s") == 17
    assert params[0] == "test-request-001"
    assert params[1] == "customer-001"
    assert params[3] == json.dumps(["employee_count"])
    assert params[10] == 0
    assert params[14] == 350
    assert params[15] == json.dumps({"employee_count": 100})
    assert params[16] == entry["created_at"]

    connection.commit.assert_not_called()


def test_save_postgres_request_rejects_ownership_change():
    from unittest.mock import MagicMock
    from postgres_database import save_postgres_request
    import pytest

    connection = MagicMock()
    connection.execute.return_value.rowcount = 0

    with pytest.raises(
        ValueError,
        match="Cannot change request customer ownership",
    ):
        save_postgres_request(
            connection,
            {
                "request_id": "test-request-001",
                "customer_id": "different-customer",
                "domain": "example.com",
                "need": ["employee_count"],
                "status": "success",
                "created_at": "2026-11-25T20:00:00+00:00",
            },
        )

    connection.commit.assert_not_called()

def test_get_postgres_requests():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_requests

    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = []

    result = get_postgres_requests(
        connection,
        "customer",
        "customer-001",
        10,
    )

    sql, params = connection.execute.call_args.args

    assert "customer_id = %s" in sql
    assert "ORDER BY created_at DESC" in sql
    assert "LIMIT %s" in sql
    assert params == ("customer", "customer-001", 10)
    assert result == []


def test_get_postgres_request():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_request

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = None

    result = get_postgres_request(
        connection,
        "request-001",
        "customer",
        "customer-001",
    )

    sql, params = connection.execute.call_args.args

    assert "request_id = %s" in sql
    assert "customer_id = %s" in sql
    assert params == (
        "request-001",
        "customer",
        "customer-001",
    )
    assert result is None

def test_postgres_health_success(monkeypatch):
    import main
    from fastapi.testclient import TestClient
    from unittest.mock import AsyncMock

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "validate_postgres_startup", lambda: None
    )
    monkeypatch.setattr(
        main, "rate_limit_cleanup_loop",
        AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        main, "check_postgres_health", lambda: True
    )

    with TestClient(main.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "connected"
    assert response.json()["database_engine"] == "postgres"
    assert "db_path" not in response.json()


def test_postgres_health_failure(monkeypatch):
    import main
    from fastapi.testclient import TestClient
    from unittest.mock import AsyncMock

    def unavailable():
        raise RuntimeError("Database connection failed")

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "validate_postgres_startup", lambda: None
    )
    monkeypatch.setattr(
        main, "rate_limit_cleanup_loop",
        AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        main, "check_postgres_health", unavailable
    )

    with TestClient(main.app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["detail"] == "Database unavailable"

def test_get_postgres_stats():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_stats

    connection = MagicMock()

    metrics = MagicMock()
    metrics.fetchone.return_value = (
        4, 1, 1, 3, 1, 1, 1, 0.30, 150.0
    )

    providers = MagicMock()
    providers.fetchall.return_value = [
        ("apollo", 2),
        ("hunter", 1),
    ]

    connection.execute.side_effect = [
        metrics,
        providers,
    ]

    result = get_postgres_stats(
        connection, "customer", "customer-001"
    )

    assert result["total_requests"] == 4
    assert result["rejected_requests"] == 1
    assert result["completed_requests"] == 3
    assert result["fallback_requests"] == 1
    assert result["successful_requests"] == 1
    assert result["mock_requests"] == 1
    assert result["failed_requests"] == 1
    assert result["success_rate"] == 25.0
    assert result["fallback_rate"] == 25.0
    assert result["estimated_total_cost"] == 0.30
    assert result["average_latency_ms"] == 150.0
    assert result["provider_usage"] == {
        "apollo": 2,
        "hunter": 1,
    }

    for call in connection.execute.call_args_list:
        assert call.args[1] == (
            "customer", "customer-001"
        )


def test_get_postgres_stats_empty():
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_stats

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = (
        0, 0, 0, 0, 0, 0, 0, 0, 0
    )
    connection.execute.return_value.fetchall.return_value = []

    result = get_postgres_stats(
        connection, "customer", "empty-customer"
    )

    assert result["total_requests"] == 0
    assert result["success_rate"] == 0
    assert result["fallback_rate"] == 0
    assert result["provider_usage"] == {}
    assert result["estimated_total_cost"] == 0
    assert result["average_latency_ms"] == 0

def test_sqlite_stats_customer_isolation(monkeypatch):
    import main
    import sqlite3
    import uuid

    connection = sqlite3.connect(":memory:")

    try:
        connection.execute("""
            CREATE TABLE requests (
                customer_id TEXT,
                status TEXT,
                provider TEXT,
                fallback_used INTEGER,
                cost REAL,
                latency_ms INTEGER
            )
        """)

        customer_a = str(uuid.uuid4())
        customer_b = str(uuid.uuid4())

        connection.executemany(
            "INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?)",
            [
                (customer_a, "success", "apollo", 0, 0.10, 100),
                (customer_a, "mock", "hunter", 0, 0, 100),
                (customer_a, "error", "apollo", 0, 0, 200),
                (customer_a, "rejected", None, 0, 0, None),
                (customer_b, "success", "pdl", 0, 0.50, 300),
            ],
        )

        monkeypatch.setattr(main, "DB_ENGINE", "sqlite")
        monkeypatch.setattr(main, "conn", connection)

        stats_a = main.get_stats({
            "type": "customer",
            "customer_id": customer_a,
        })

        assert stats_a["total_requests"] == 4
        assert stats_a["successful_requests"] == 1
        assert stats_a["mock_requests"] == 1
        assert stats_a["failed_requests"] == 1
        assert stats_a["rejected_requests"] == 1
        assert stats_a["success_rate"] == 25.0
        assert stats_a["estimated_total_cost"] == 0.10
        assert "pdl" not in stats_a["provider_usage"]

        stats_b = main.get_stats({
            "type": "customer",
            "customer_id": customer_b,
        })

        assert stats_b["total_requests"] == 1
        assert stats_b["success_rate"] == 100.0
        assert stats_b["estimated_total_cost"] == 0.50

        admin_stats = main.get_stats({
            "type": "system",
            "customer_id": None,
        })

        assert admin_stats["total_requests"] == 5
        assert admin_stats["successful_requests"] == 2
        assert admin_stats["success_rate"] == 40.0

    finally:
        connection.close()

def test_postgres_connection_timeout(monkeypatch):
    import psycopg
    from unittest.mock import MagicMock
    from postgres_database import get_postgres_connection

    database_url = "postgresql://test:fake@localhost/test_db"

    monkeypatch.setenv("DATABASE_URL", database_url)

    mock_connect = MagicMock()
    monkeypatch.setattr(psycopg, "connect", mock_connect)

    get_postgres_connection()

    mock_connect.assert_called_once_with(
        database_url,
        connect_timeout=5,
    )


def test_postgres_connection_missing_url(monkeypatch):
    import pytest
    from postgres_database import get_postgres_connection

    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(
        ValueError,
        match="DATABASE_URL is required for PostgreSQL",
    ):
        get_postgres_connection()

def test_postgres_startup_validation_success(monkeypatch):
    import main
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient

    validate = MagicMock()

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "validate_postgres_startup", validate
    )

    with TestClient(main.app):
        validate.assert_called_once()


def test_postgres_startup_validation_failure(monkeypatch):
    import main
    import pytest
    from fastapi.testclient import TestClient

    def unavailable():
        raise RuntimeError("Database unavailable")

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")
    monkeypatch.setattr(
        main, "validate_postgres_startup", unavailable
    )

    with pytest.raises(
        RuntimeError,
        match="PostgreSQL startup validation failed",
    ):
        with TestClient(main.app):
            pass


def test_sqlite_startup_skips_postgres_validation(monkeypatch):
    import main
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient

    validate = MagicMock()

    monkeypatch.setattr(main, "DB_ENGINE", "sqlite")
    monkeypatch.setattr(
        main, "validate_postgres_startup", validate
    )

    with TestClient(main.app):
        validate.assert_not_called()

def test_postgres_schema_rejects_missing_columns():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_columns

    connection = MagicMock()

    connection.execute.return_value.fetchall.return_value = [
        ("customers", "customer_id"),
        ("customers", "name"),
        ("customers", "monthly_limit"),
        ("customers", "active"),
        ("customers", "created_at"),
    ]

    with pytest.raises(
        RuntimeError,
        match="Missing columns in customers: api_key_hash",
    ):
        validate_postgres_columns(connection)

def test_postgres_schema_rejects_incorrect_column_type():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_column_types

    connection = MagicMock()

    connection.execute.return_value.fetchall.return_value = [
        ("customers", "customer_id", "text"),
        ("customers", "name", "text"),
        ("customers", "api_key_hash", "text"),
        ("customers", "monthly_limit", "text"),
        ("customers", "active", "integer"),
        ("customers", "created_at", "text"),
    ]

    with pytest.raises(
        RuntimeError,
        match=r"customers\.monthly_limit; expected integer, found text",
    ):
        validate_postgres_column_types(connection)

def test_postgres_schema_rejects_missing_constraint():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_constraints

    connection = MagicMock()

    connection.execute.return_value.fetchall.return_value = [
        ("customers", "PRIMARY KEY (customer_id)"),
        ("customer_usage", "PRIMARY KEY (customer_id, period)"),
        (
            "customer_usage",
            "FOREIGN KEY (customer_id) REFERENCES customers(customer_id)",
        ),
        ("requests", "PRIMARY KEY (request_id)"),
        ("admin_audit_logs", "PRIMARY KEY (id)"),
    ]

    with pytest.raises(
        RuntimeError,
        match=r"customers: UNIQUE \(api_key_hash\)",
    ):
        validate_postgres_constraints(connection)

def test_postgres_startup_rejects_missing_table_permission():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_permissions

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = (False,)

    with pytest.raises(
        RuntimeError,
        match=r"Missing PostgreSQL permission: customers\.SELECT",
    ):
        validate_postgres_permissions(connection)


def test_postgres_startup_rejects_missing_sequence_permission():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_permissions

    connection = MagicMock()

    def answer(sql, params=None):
        cursor = MagicMock()

        if 'has_table_privilege' in sql:
            cursor.fetchone.return_value = (True,)

        elif 'pg_get_serial_sequence' in sql:
            cursor.fetchone.return_value = (
                'public.admin_audit_logs_id_seq',
            )

        elif 'has_sequence_privilege' in sql:
            assert params == ('public.admin_audit_logs_id_seq',)
            assert 'USAGE' in sql
            cursor.fetchone.return_value = (False,)

        else:
            raise AssertionError(sql)

        return cursor

    connection.execute.side_effect = answer

    with pytest.raises(
        RuntimeError,
        match="Missing audit log sequence USAGE permission",
    ):
        validate_postgres_permissions(connection)

def test_postgres_schema_rejects_nullable_required_column():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_nullability

    connection = MagicMock()

    connection.execute.return_value.fetchall.return_value = [
        ("customers", "customer_id", "NO"),
        ("customers", "name", "NO"),
        ("customers", "api_key_hash", "YES"),
        ("customers", "monthly_limit", "NO"),
        ("customers", "active", "NO"),
        ("customers", "created_at", "NO"),
    ]

    with pytest.raises(
        RuntimeError,
        match=r"Missing NOT NULL constraint: customers\.api_key_hash",
    ):
        validate_postgres_nullability(connection)

def test_security_response_headers():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as security_client:
        for path, expected_status in [
            ("/openapi.json", 200),
            ("/nonexistent-security-test", 404),
        ]:
            response = security_client.get(path)

            assert response.status_code == expected_status
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["X-Frame-Options"] == "DENY"
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.headers["Permissions-Policy"] == (
                "camera=(), microphone=(), geolocation=()"
            )

def test_trusted_host_protection():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as security_client:
        allowed_response = security_client.get(
            "/openapi.json",
            headers={"Host": "localhost"},
        )

        assert allowed_response.status_code == 200

        blocked_response = security_client.get(
            "/openapi.json",
            headers={"Host": "malicious.example"},
        )

        assert blocked_response.status_code == 400
        assert "Invalid host header" in blocked_response.text

def test_customer_rate_limit_enforced(monkeypatch):
    import main

    from datetime import datetime, timezone

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 12, 30, 15, tzinfo=timezone.utc)

    monkeypatch.setattr(main, "datetime", FixedDateTime)

    monkeypatch.setattr(main, "RATE_LIMIT_PER_MINUTE", 2)

    customer = main.create_customer("Rate Limit Test")
    customer_id = customer["customer_id"]

    try:
        assert main.enforce_customer_rate_limit(customer_id) == 1
        assert main.enforce_customer_rate_limit(customer_id) == 2

        with pytest.raises(HTTPException) as exc_info:
            main.enforce_customer_rate_limit(customer_id)

        assert exc_info.value.status_code == 429
        assert exc_info.value.detail == "Request rate limit exceeded"

        retry_after = int(exc_info.value.headers["Retry-After"])
        assert 1 <= retry_after <= 60

    finally:
        main.cursor.execute(
            "DELETE FROM customer_rate_limits WHERE customer_id = ?",
            (customer_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

def test_customer_rate_limit_isolation(monkeypatch):
    import main
    from datetime import datetime, timezone

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 12, 30, 15, tzinfo=timezone.utc)

    monkeypatch.setattr(main, "datetime", FixedDateTime)
    monkeypatch.setattr(main, "RATE_LIMIT_PER_MINUTE", 1)

    customer_a = main.create_customer("Rate Limit Customer A")
    customer_b = main.create_customer("Rate Limit Customer B")

    try:
        assert main.enforce_customer_rate_limit(
            customer_a["customer_id"]
        ) == 1

        with pytest.raises(HTTPException) as exc_info:
            main.enforce_customer_rate_limit(
                customer_a["customer_id"]
            )

        assert exc_info.value.status_code == 429

        assert main.enforce_customer_rate_limit(
            customer_b["customer_id"]
        ) == 1

    finally:
        for customer in (customer_a, customer_b):
            main.cursor.execute(
                "DELETE FROM customer_rate_limits WHERE customer_id = ?",
                (customer["customer_id"],),
            )
            main.cursor.execute(
                "DELETE FROM customers WHERE customer_id = ?",
                (customer["customer_id"],),
            )

        main.conn.commit()

def test_customer_rate_limit_http_response(monkeypatch):
    import main
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 29, 12, 30, 15, tzinfo=timezone.utc)

    monkeypatch.setattr(main, "datetime", FixedDateTime)
    monkeypatch.setattr(main, "RATE_LIMIT_PER_MINUTE", 2)

    customer = main.create_customer("HTTP Rate Limit Test")
    customer_id = customer["customer_id"]
    headers = {"x-api-key": customer["api_key"]}

    try:
        with TestClient(main.app) as rate_client:
            first = rate_client.get("/requests", headers=headers)
            second = rate_client.get("/requests", headers=headers)
            third = rate_client.get("/requests", headers=headers)

        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 429
        assert third.json()["detail"] == "Request rate limit exceeded"
        assert third.headers["Retry-After"] == "45"

    finally:
        main.cursor.execute(
            "DELETE FROM customer_rate_limits WHERE customer_id = ?",
            (customer_id,),
        )
        main.cursor.execute(
            "DELETE FROM customers WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

def test_sqlite_rate_limit_cleanup():
    import main
    import uuid

    customer_id = f"cleanup-test-{uuid.uuid4()}"
    cutoff = 1795953600

    try:
        main.consume_sqlite_rate_limit(
            customer_id, cutoff - 60, 10
        )

        main.consume_sqlite_rate_limit(
            customer_id, cutoff, 10
        )

        main.consume_sqlite_rate_limit(
            customer_id, cutoff + 60, 10
        )

        deleted = main.cleanup_sqlite_rate_limits(cutoff)

        assert deleted >= 1

        rows = main.cursor.execute(
            """
            SELECT window_start, request_count
            FROM customer_rate_limits
            WHERE customer_id = ?
            ORDER BY window_start
            """,
            (customer_id,),
        ).fetchall()

        assert [tuple(row) for row in rows] == [
            (cutoff, 1),
            (cutoff + 60, 1),
        ]

    finally:
        main.cursor.execute(
            "DELETE FROM customer_rate_limits WHERE customer_id = ?",
            (customer_id,),
        )
        main.conn.commit()

def test_rate_limit_cleanup_loop(monkeypatch):
    import asyncio
    import main
    import pytest

    calls = []

    async def fake_sleep(seconds):
        assert seconds == 3600

        if calls:
            raise asyncio.CancelledError()

    def fake_cleanup():
        calls.append("cleanup")
        return 3

    monkeypatch.setattr(
        main.asyncio, "sleep", fake_sleep
    )

    monkeypatch.setattr(
        main, "cleanup_expired_rate_limits", fake_cleanup
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main.rate_limit_cleanup_loop())

    assert calls == ["cleanup"]

def test_rate_limit_cleanup_graceful_shutdown(monkeypatch):
    import asyncio
    import main

    events = []

    async def fake_cleanup_loop():
        events.append("started")

        try:
            await asyncio.Event().wait()
        finally:
            events.append("cancelled")

    monkeypatch.setattr(
        main,
        "rate_limit_cleanup_loop",
        fake_cleanup_loop,
    )

    async def verify_lifespan():
        async with main.lifespan(main.app):
            await asyncio.sleep(0)
            assert events == ["started"]

        assert events == ["started", "cancelled"]

    asyncio.run(verify_lifespan())

def test_postgres_required_columns_regression():
    import pytest
    from unittest.mock import MagicMock
    from postgres_database import validate_postgres_columns

    required = {
        "customers": [
            "customer_id", "name", "api_key_hash",
            "monthly_limit", "active", "created_at",
        ],
        "customer_usage": [
            "customer_id", "period", "request_count",
        ],
        "requests": [
            "request_id", "customer_id", "domain",
            "need", "max_cost", "max_latency_ms",
            "status", "reason", "provider",
            "original_provider", "fallback_used",
            "fallback_reason", "cost", "latency_ms",
            "actual_provider_latency_ms",
            "result", "created_at",
        ],
        "admin_audit_logs": [
            "id", "action", "customer_id",
            "actor", "created_at",
        ],
        "customer_rate_limits": [
            "customer_id", "window_start", "request_count",
        ],
        "customer_sessions": [
            "session_token_hash",
            "customer_id",
            "created_at",
            "expires_at",
        ],
    }

    rows = [
        (table, column)
        for table, columns in required.items()
        for column in columns
    ]

    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = rows

    validate_postgres_columns(connection)

    for table, column in rows:
        connection.execute.return_value.fetchall.return_value = [
            row for row in rows
            if row != (table, column)
        ]

        with pytest.raises(
            RuntimeError,
            match=f"Missing columns in {table}: {column}",
        ):
            validate_postgres_columns(connection)

def test_security_headers_on_unhandled_error(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    async def failing_endpoint():
        raise RuntimeError("Synthetic internal error")

    monkeypatch.setattr(
        main.app.router,
        "routes",
        list(main.app.router.routes),
    )

    main.app.add_api_route(
        "/__test_internal_error",
        failing_endpoint,
        methods=["GET"],
    )

    with TestClient(
        main.app,
        raise_server_exceptions=False,
    ) as client:
        response = client.get("/__test_internal_error")

    assert response.status_code == 500
    assert response.headers.get(
        "X-Content-Type-Options"
    ) == "nosniff"
    assert response.headers.get(
        "X-Frame-Options"
    ) == "DENY"
    assert response.headers.get(
        "Referrer-Policy"
    ) == "no-referrer"
    assert response.headers.get(
        "Permissions-Policy"
    ) == "camera=(), microphone=(), geolocation=()"

    assert "Synthetic internal error" not in response.text

def test_shutdown_waits_for_active_cleanup(monkeypatch):
    import asyncio
    import threading
    import main
    import pytest

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    async def fake_sleep(seconds):
        assert seconds == 3600

    def fake_cleanup():
        started.set()

        if not release.wait(timeout=5):
            raise RuntimeError("Test cleanup timed out")

        finished.set()
        return 1

    monkeypatch.setattr(
        main.asyncio, "sleep", fake_sleep
    )
    monkeypatch.setattr(
        main, "cleanup_expired_rate_limits", fake_cleanup
    )

    async def verify_shutdown():
        task = asyncio.create_task(
            main.rate_limit_cleanup_loop()
        )

        try:
            assert await asyncio.to_thread(
                started.wait, 3
            )

            task.cancel()

            done, pending = await asyncio.wait(
                {task}, timeout=0.05
            )

            assert task in pending
            assert not finished.is_set()

            release.set()

            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=3)

            assert finished.is_set()

        finally:
            release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(
                    task, return_exceptions=True
                )

    asyncio.run(verify_shutdown())

def test_ip_rate_limit_enforcement(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_PER_MINUTE", 3
    )

    monkeypatch.setattr(
        main, "ip_rate_limit_records", {}
    )

    monkeypatch.setattr(
        main.time, "monotonic", lambda: 6015.0
    )

    client_ip = "192.0.2.10"

    for _ in range(3):
        allowed, retry_after = (
            main.consume_ip_rate_limit(client_ip)
        )

        assert allowed is True
        assert retry_after == 45

    allowed, retry_after = (
        main.consume_ip_rate_limit(client_ip)
    )

    assert allowed is False
    assert retry_after == 45

def test_ip_rate_limit_isolation_and_reset(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_PER_MINUTE", 2
    )

    monkeypatch.setattr(
        main, "ip_rate_limit_records", {}
    )

    clock = [6015.0]

    monkeypatch.setattr(
        main.time, "monotonic", lambda: clock[0]
    )

    ip_a = "192.0.2.10"
    ip_b = "192.0.2.20"

    assert main.consume_ip_rate_limit(ip_a)[0] is True
    assert main.consume_ip_rate_limit(ip_a)[0] is True
    assert main.consume_ip_rate_limit(ip_a)[0] is False

    assert main.consume_ip_rate_limit(ip_b)[0] is True

    clock[0] = 6060.0

    assert main.consume_ip_rate_limit(ip_a) == (True, 60)
    assert main.consume_ip_rate_limit(ip_b) == (True, 60)

def test_ip_rate_limit_concurrency(monkeypatch):
    import main
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_PER_MINUTE", 5
    )

    monkeypatch.setattr(
        main, "ip_rate_limit_records", {}
    )

    monkeypatch.setattr(
        main.time, "monotonic", lambda: 6015.0
    )

    client_ip = "192.0.2.30"
    barrier = Barrier(20)

    def send_request():
        barrier.wait(timeout=5)
        return main.consume_ip_rate_limit(client_ip)[0]

    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [
            executor.submit(send_request)
            for _ in range(20)
        ]

        results = [
            future.result(timeout=10)
            for future in futures
        ]

    assert results.count(True) == 5
    assert results.count(False) == 15

    assert main.ip_rate_limit_records[client_ip][1] == 5

def test_ip_rate_limit_memory_protection(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_MAX_ENTRIES", 3
    )

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_PER_MINUTE", 5
    )

    monkeypatch.setattr(
        main, "ip_rate_limit_records", {}
    )

    clock = [6015.0]

    monkeypatch.setattr(
        main.time, "monotonic", lambda: clock[0]
    )

    for i in range(1, 4):
        assert main.consume_ip_rate_limit(
            f"192.0.2.{i}"
        )[0] is True

    assert len(main.ip_rate_limit_records) == 3

    assert main.consume_ip_rate_limit(
        "192.0.2.4"
    )[0] is False

    assert len(main.ip_rate_limit_records) == 3

    assert main.consume_ip_rate_limit(
        "192.0.2.1"
    )[0] is True

    clock[0] = 6060.0

    assert main.consume_ip_rate_limit(
        "192.0.2.4"
    )[0] is True

    assert len(main.ip_rate_limit_records) == 1
    assert "192.0.2.4" in main.ip_rate_limit_records

def test_ip_rate_limit_http_rejection(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(
        main, "IP_RATE_LIMIT_PER_MINUTE", 2
    )

    monkeypatch.setattr(
        main, "ip_rate_limit_records", {}
    )

    with TestClient(main.app) as client:
        first = client.get("/requests")
        second = client.get("/requests")

        third = client.get(
            "/requests",
            headers={"X-Forwarded-For": "192.0.2.50"}
        )

    assert first.status_code == 401
    assert second.status_code == 401
    assert third.status_code == 429

    assert third.json()["detail"] == (
        "IP request rate limit exceeded"
    )

    assert 1 <= int(third.headers["Retry-After"]) <= 60

    assert third.headers["X-Content-Type-Options"] == "nosniff"
    assert third.headers["X-Frame-Options"] == "DENY"

def test_production_configuration():
    import os
    import sys
    import secrets
    import subprocess

    base_env = os.environ.copy()

    base_env.update({
        "AGENT_ROUTER_ENV": "production",
        "AGENT_ROUTER_DB_ENGINE": "postgres",
        "DATABASE_URL": "postgresql://localhost/test",
        "ROUTER_API_KEY": secrets.token_urlsafe(32),
        "AGENT_ROUTER_ALLOWED_HOSTS": "api.example.com",
    })

    cases = [
        (
            {"AGENT_ROUTER_DB_ENGINE": "sqlite"},
            "Production requires PostgreSQL",
        ),
        (
            {"DATABASE_URL": ""},
            "Production requires DATABASE_URL",
        ),
        (
            {"ROUTER_API_KEY": "weak-key"},
            "Production requires a ROUTER_API_KEY",
        ),
        (
            {"ROUTER_API_KEY": ""},
            "Production requires a ROUTER_API_KEY",
        ),
        (
            {"AGENT_ROUTER_ALLOWED_HOSTS": "*"},
            "Production requires explicit non-development allowed hosts",
        ),
        (
            {"AGENT_ROUTER_ALLOWED_HOSTS": "localhost"},
            "Production requires explicit non-development allowed hosts",
        ),
        (
            {"AGENT_ROUTER_ALLOWED_HOSTS": ""},
            "Production requires explicit allowed hosts",
        ),
        (
            {"AGENT_ROUTER_ALLOWED_HOSTS": ",,,"},
            "Production allowed hosts cannot be empty",
        ),
    ]

    for overrides, expected_error in cases:
        env = base_env.copy()
        env.update(overrides)

        result = subprocess.run(
            [sys.executable, "-c", "import main"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

        assert result.returncode != 0
        assert expected_error in result.stderr

    result = subprocess.run(
        [sys.executable, "-c", "import main"],
        env=base_env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr

def test_production_rejects_mock_provider_result(monkeypatch):
    import main

    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "choose_provider", lambda need: "apollo")
    monkeypatch.setattr(main, "is_live_provider", lambda provider: True)

    monkeypatch.setattr(
        main,
        "execute_live_provider",
        lambda provider, domain: {
            "organization": {
                "employee_count": 100
            },
            "mock": True
        }
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"]
            }
        )

    assert response.status_code == 502
    assert response.json()["reason"] == "provider_unavailable"

def test_employee_count_validation():
    import main

    valid_counts = [0, 1, 100, 9400, 1000000]

    invalid_counts = [
        None,
        -1,
        -100,
        True,
        False,
        "100",
        "",
        100.5,
        100.0,
        [],
        {},
    ]

    for value in valid_counts:
        assert main.is_valid_employee_count(value), repr(value)

    for value in invalid_counts:
        assert not main.is_valid_employee_count(value), repr(value)

def test_invalid_primary_employee_count(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "get_live_fallback_provider",
        lambda *args: None
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: True
    )

    with TestClient(main.app) as client:
        for provider in ["apollo", "pdl"]:
            monkeypatch.setattr(
                main, "choose_provider",
                lambda need: provider
            )

            for value in [None, -1, True, "100", 100.5]:
                result = (
                    {"organization": {"employee_count": value}}
                    if provider == "apollo"
                    else {"employee_count": value}
                )

                monkeypatch.setattr(
                    main, "execute_live_provider",
                    lambda *args: result
                )

                response = client.post(
                    "/enrich",
                    headers={"x-api-key": main.ROUTER_API_KEY},
                    json={
                        "domain": "example.com",
                        "need": ["employee_count"]
                    }
                )

                assert response.status_code == 502
                assert response.json()["reason"] == "provider_unavailable"

def test_invalid_fallback_employee_count(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: True
    )

    with TestClient(main.app) as client:
        for primary, fallback in [
            ("apollo", "pdl"),
            ("pdl", "apollo"),
        ]:
            monkeypatch.setattr(
                main, "choose_provider",
                lambda need: primary
            )

            monkeypatch.setattr(
                main, "get_live_fallback_provider",
                lambda *args: fallback
            )

            for value in [None, -1, True, "100", 100.5]:

                def fake_provider(provider, domain):
                    if provider == primary:
                        raise RuntimeError("Provider unavailable")

                    if provider == "apollo":
                        return {
                            "organization": {
                                "employee_count": value
                            }
                        }

                    return {"employee_count": value}

                monkeypatch.setattr(
                    main,
                    "execute_live_provider",
                    fake_provider
                )

                response = client.post(
                    "/enrich",
                    headers={"x-api-key": main.ROUTER_API_KEY},
                    json={
                        "domain": "example.com",
                        "need": ["employee_count"]
                    }
                )

                assert response.status_code == 502
                assert response.json()["reason"] == "provider_unavailable"

def test_hunter_verified_email_filter(monkeypatch):
    import main
    import json
    from unittest.mock import MagicMock

    monkeypatch.setattr(
        main, "HUNTER_API_KEY", "test-key"
    )

    payload = {
        "data": {
            "domain": "example.com",
            "organization": "Example",
            "emails": [
                {
                    "value": "valid@example.com",
                    "verification": {"status": "valid"}
                },
                {
                    "value": "unknown@example.com",
                    "verification": {"status": "unknown"}
                },
                {
                    "value": "invalid@example.com",
                    "verification": {"status": "invalid"}
                },
                {
                    "value": "acceptall@example.com",
                    "verification": {"status": "accept_all"}
                },
                {
                    "value": "unverified@example.com"
                },
                {
                    "value": "",
                    "verification": {"status": "valid"}
                },
                {
                    "value": None,
                    "verification": {"status": "valid"}
                },
                None
            ]
        }
    }

    mock_response = MagicMock()
    mock_response.read.return_value = (
        json.dumps(payload).encode("utf-8")
    )

    mock_connection = MagicMock()
    mock_connection.__enter__.return_value = mock_response

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        lambda *args, **kwargs: mock_connection
    )

    result = main.call_hunter("example.com")

    emails = result["verified_emails"]

    assert len(emails) == 1
    assert emails[0]["email"] == "valid@example.com"
    assert emails[0]["verification"]["status"] == "valid"

def test_vp_sales_title_accuracy(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "hunter"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: True
    )

    valid_titles = [
        "Vice President of Sales",
        "VP of Sales",
        "Senior Vice President of Sales",
        "SVP of Sales",
        "EVP of Sales",
        "VP Sales",
    ]

    invalid_titles = [
        "Sales Manager",
        "Sales Representative",
        "VP of Marketing",
        "Revenue Analyst",
        "Commercial Manager",
        "Sales Director",
        "Account Executive",
        None,
        "",
    ]

    people = [
        {
            "email": f"person{i}@example.com",
            "position": title,
            "verification": {"status": "valid"}
        }
        for i, title in enumerate(
            valid_titles + invalid_titles
        )
    ]

    monkeypatch.setattr(
        main,
        "execute_live_provider",
        lambda *args: {
            "domain": "example.com",
            "verified_emails": people
        }
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["vp_sales"]
            }
        )

    assert response.status_code == 200

    result = response.json()["result"]

    returned_titles = [
        person["position"]
        for person in result["vp_sales"]
    ]

    assert returned_titles == valid_titles
    assert "verified_emails" not in result

def test_hunter_multiple_needs(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "hunter"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: True
    )

    people = [
        {
            "email": "vp@example.com",
            "position": "VP of Sales",
            "verification": {"status": "valid"}
        },
        {
            "email": "manager@example.com",
            "position": "Sales Manager",
            "verification": {"status": "valid"}
        }
    ]

    monkeypatch.setattr(
        main,
        "execute_live_provider",
        lambda *args: {
            "domain": "example.com",
            "organization": "Example",
            "verified_emails": people
        }
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["verified_email", "vp_sales"]
            }
        )

    assert response.status_code == 200

    result = response.json()["result"]

    assert len(result["verified_emails"]) == 2
    assert len(result["vp_sales"]) == 1
    assert result["vp_sales"][0]["email"] == "vp@example.com"
    assert result["domain"] == "example.com"
    assert result["organization"] == "Example"

def test_advanced_vp_sales_titles():
    import main

    valid_titles = [
        "VP, Sales",
        "V.P. of Sales",
        "VP - Global Sales",
        "Vice-President of Sales",
        "EVP of International Sales",
        "SVP, Regional Sales",
        "VICE PRESIDENT OF SALES",
        "  VP   of   Sales  ",
    ]

    invalid_titles = [
        "Assistant to VP of Sales",
        "Former VP of Sales",
        "Retired VP of Sales",
        "Associate VP of Sales",
        "Deputy VP of Sales",
        "Aspiring VP of Sales",
        "Sales Manager",
        "VP of Marketing",
        "Sales Intern",
        None,
        "",
        123,
    ]

    for title in valid_titles:
        assert main.is_vp_sales_title(title), title

    for title in invalid_titles:
        assert not main.is_vp_sales_title(title), title

def test_hunter_independent_executive_identification(monkeypatch):
    import main
    import json
    from unittest.mock import MagicMock

    monkeypatch.setattr(main, "HUNTER_API_KEY", "test-key")
    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "hunter"
    )

    payload = {
        "data": {
            "domain": "example.com",
            "organization": "Example",
            "emails": [
                {
                    "value": "vp@example.com",
                    "position": "VP of Sales",
                    "verification": {"status": "unknown"}
                },
                {
                    "value": "manager@example.com",
                    "position": "Sales Manager",
                    "verification": {"status": "valid"}
                }
            ]
        }
    }

    mock_response = MagicMock()
    mock_response.read.return_value = (
        json.dumps(payload).encode("utf-8")
    )

    mock_connection = MagicMock()
    mock_connection.__enter__.return_value = mock_response

    monkeypatch.setattr(
        main.urllib.request,
        "urlopen",
        lambda *args, **kwargs: mock_connection
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["verified_email", "vp_sales"]
            }
        )

    assert response.status_code == 200

    result = response.json()["result"]

    assert len(result["vp_sales"]) == 1
    assert result["vp_sales"][0]["position"] == "VP of Sales"
    assert result["vp_sales"][0]["email"] is None
    assert result["vp_sales"][0]["email_verified"] is False

    assert len(result["verified_emails"]) == 1
    assert result["verified_emails"][0]["email"] == "manager@example.com"
    assert result["verified_emails"][0]["email_verified"] is True

    assert "contacts" not in result
    assert "vp@example.com" not in response.text

def test_cumulative_provider_cost():
    import main

    assert main.calculate_attempt_cost([]) == 0.0
    assert main.calculate_attempt_cost(["apollo"]) == 0.03
    assert main.calculate_attempt_cost(["pdl"]) == 0.08
    assert main.calculate_attempt_cost(["hunter"]) == 0.05

    assert main.calculate_attempt_cost(
        ["apollo", "pdl"]
    ) == 0.11

    assert main.calculate_attempt_cost(
        ["pdl", "apollo"]
    ) == 0.11

    assert main.calculate_attempt_cost(
        ["apollo", "apollo"]
    ) == 0.06


def test_cumulative_provider_budget():
    import main

    assert main.can_attempt_provider("apollo", [], 0.03)
    assert not main.can_attempt_provider("apollo", [], 0.02)

    assert not main.can_attempt_provider(
        "pdl", ["apollo"], 0.10
    )

    assert main.can_attempt_provider(
        "pdl", ["apollo"], 0.11
    )

    assert not main.can_attempt_provider(
        "apollo", ["pdl"], 0.10
    )

    assert main.can_attempt_provider(
        "apollo", ["pdl"], 0.15
    )

    assert main.can_attempt_provider(
        "pdl", ["apollo"], None
    )

    assert not main.can_attempt_provider(
        "unknown", [], None
    )

    assert not main.can_attempt_provider(
        "apollo", [], 0.0
    )

def test_unavailable_provider_fallback_budget(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider == "pdl"
    )

    def fake_execute(provider, domain):
        attempted.append(provider)
        return {"employee_count": 100}

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.05
            }
        )

        assert response.status_code == 502
        assert attempted == []

        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.08
            }
        )

        assert response.status_code == 200
        assert attempted == ["pdl"]

        data = response.json()

        assert data["provider"] == "pdl"
        assert data["original_provider"] == "apollo"
        assert data["fallback_used"] is True
        assert data["cost"] == 0.08
        assert data["latency_ms"] == 1800

def test_unavailable_provider_fallback_latency(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider == "pdl"
    )

    def fake_execute(provider, domain):
        attempted.append(provider)
        return {"employee_count": 100}

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.10,
                "max_latency_ms": 1000
            }
        )

        assert response.status_code == 502
        assert attempted == []

        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.10,
                "max_latency_ms": 1800
            }
        )

        assert response.status_code == 200
        assert attempted == ["pdl"]

        data = response.json()

        assert data["provider"] == "pdl"
        assert data["fallback_used"] is True
        assert data["latency_ms"] == 1800
        assert data["cost"] == 0.08

def test_failed_provider_cumulative_budget(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    def fake_execute(provider, domain):
        attempted.append(provider)

        if provider == "apollo":
            raise RuntimeError("Simulated Apollo outage")

        return {"employee_count": 100}

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.10
            }
        )

        assert response.status_code == 502
        assert attempted == ["apollo"]
        assert response.json()["cost"] == 0.03
        assert response.json()["reason"] == "provider_unavailable"

        attempted.clear()

        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.11
            }
        )

        assert response.status_code == 200
        assert attempted == ["apollo", "pdl"]

        data = response.json()

        assert data["provider"] == "pdl"
        assert data["original_provider"] == "apollo"
        assert data["fallback_used"] is True
        assert data["cost"] == 0.11

def test_reverse_fallback_cumulative_budget(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "pdl"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    def fake_execute(provider, domain):
        attempted.append(provider)

        if provider == "pdl":
            raise RuntimeError("Simulated PDL outage")

        return {
            "organization": {
                "employee_count": 100
            }
        }

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.10
            }
        )

        assert response.status_code == 502
        assert attempted == ["pdl"]
        assert response.json()["cost"] == 0.08
        assert response.json()["reason"] == "provider_unavailable"

        attempted.clear()

        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.11
            }
        )

        assert response.status_code == 200
        assert attempted == ["pdl", "apollo"]

        data = response.json()

        assert data["provider"] == "apollo"
        assert data["original_provider"] == "pdl"
        assert data["fallback_used"] is True
        assert data["cost"] == 0.11

def test_double_provider_failure_cost(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    def fake_execute(provider, domain):
        attempted.append(provider)
        raise RuntimeError("Simulated provider outage")

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"],
                "max_cost": 0.11
            }
        )

        assert response.status_code == 502
        assert attempted == ["apollo", "pdl"]

        data = response.json()

        assert data["status"] == "error"
        assert data["reason"] == "provider_unavailable"
        assert data["provider"] == "pdl"
        assert data["cost"] == 0.11

def test_single_provider_failure_cost(monkeypatch):
    import main

    scenarios = [
        ("hunter", ["verified_email"], 0.05),
        ("apollo", ["employee_count"], 0.03),
        ("pdl", ["employee_count"], 0.08),
    ]

    for provider, need, expected_cost in scenarios:
        attempted = []

        monkeypatch.setattr(
            main, "choose_provider",
            lambda need: provider
        )

        monkeypatch.setattr(
            main, "is_live_provider",
            lambda name: name == provider
        )

        def fake_execute(name, domain):
            attempted.append(name)
            raise RuntimeError("Simulated provider outage")

        monkeypatch.setattr(
            main, "execute_live_provider", fake_execute
        )

        with TestClient(main.app) as client:
            response = client.post(
                "/enrich",
                headers={
                    "x-api-key": main.ROUTER_API_KEY
                },
                json={
                    "domain": "example.com",
                    "need": need
                }
            )

            assert response.status_code == 502
            assert attempted == [provider]

            data = response.json()

            assert data["status"] == "error"
            assert data["provider"] == provider
            assert data["reason"] == "provider_unavailable"
            assert data["cost"] == expected_cost

def test_unavailable_provider_zero_attempt_cost(monkeypatch):
    import main

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: False
    )

    def fake_execute(provider, domain):
        attempted.append(provider)
        raise AssertionError("Provider must not execute")

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": "example.com",
                "need": ["employee_count"]
            }
        )

        assert response.status_code == 502
        assert attempted == []

        data = response.json()

        assert data["status"] == "error"
        assert data["provider"] == "apollo"
        assert data["reason"] == "provider_unavailable"
        assert data["cost"] == 0.0

def test_provider_failure_cost_persistence(monkeypatch):
    import main
    from uuid import uuid4

    scenarios = [
        ("hunter", ["verified_email"], 0.05),
        ("apollo", ["employee_count"], 0.03),
        ("pdl", ["employee_count"], 0.08),
    ]

    def fake_execute(provider, domain):
        raise RuntimeError("Simulated provider outage")

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    with TestClient(main.app) as client:
        for provider, need, expected_cost in scenarios:

            monkeypatch.setattr(
                main, "choose_provider",
                lambda need, p=provider: p
            )

            monkeypatch.setattr(
                main, "is_live_provider",
                lambda name, p=provider: name == p
            )

            domain = f"cost-test-{uuid4().hex}.example.com"

            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": domain,
                    "need": need
                }
            )

            assert response.status_code == 502
            assert response.json()["cost"] == expected_cost

            rows = main.conn.execute(
                """
                SELECT status, reason, provider, cost
                FROM requests
                WHERE domain = ?
                """,
                (domain,)
            ).fetchall()

            assert len(rows) == 1

            row = rows[0]

            assert row[0] == "error"
            assert row[1] == "provider_unavailable"
            assert row[2] == provider
            assert row[3] == expected_cost

def test_zero_attempt_cost_persistence(monkeypatch):
    import main
    from uuid import uuid4

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: False
    )

    def fake_execute(provider, domain):
        attempted.append(provider)
        raise AssertionError("Provider must not execute")

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    domain = f"zero-cost-{uuid4().hex}.example.com"

    with TestClient(main.app) as client:
        response = client.post(
            "/enrich",
            headers={"x-api-key": main.ROUTER_API_KEY},
            json={
                "domain": domain,
                "need": ["employee_count"]
            }
        )

        assert response.status_code == 502
        assert response.json()["cost"] == 0.0
        assert attempted == []

        rows = main.conn.execute(
            """
            SELECT status, reason, provider, cost,
                   fallback_used, latency_ms
            FROM requests
            WHERE domain = ?
            """,
            (domain,)
        ).fetchall()

        assert len(rows) == 1

        row = rows[0]

        assert row[0] == "error"
        assert row[1] == "provider_unavailable"
        assert row[2] == "apollo"
        assert row[3] == 0.0
        assert row[4] == 0
        assert row[5] is None

def test_cumulative_fallback_cost_persistence(monkeypatch):
    import main
    from uuid import uuid4

    attempted = []

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    with TestClient(main.app) as client:
        for fallback_succeeds in (True, False):

            attempted.clear()

            def fake_execute(provider, domain):
                attempted.append(provider)

                if provider == "apollo":
                    raise RuntimeError("Simulated Apollo outage")

                if not fallback_succeeds:
                    raise RuntimeError("Simulated PDL outage")

                return {"employee_count": 100}

            monkeypatch.setattr(
                main, "execute_live_provider", fake_execute
            )

            domain = f"fallback-cost-{uuid4().hex}.example.com"

            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": domain,
                    "need": ["employee_count"],
                    "max_cost": 0.11
                }
            )

            expected_status = (
                "success" if fallback_succeeds else "error"
            )

            assert response.status_code == (
                200 if fallback_succeeds else 502
            )

            assert attempted == ["apollo", "pdl"]
            assert response.json()["cost"] == 0.11

            rows = main.conn.execute(
                """
                SELECT status, provider, original_provider,
                       fallback_used, fallback_reason, cost
                FROM requests
                WHERE domain = ?
                """,
                (domain,)
            ).fetchall()

            assert len(rows) == 1

            row = rows[0]

            assert row[0] == expected_status
            assert row[1] == "pdl"
            assert row[2] == "apollo"
            assert row[3] == 1
            assert row[4] == "provider_unavailable"
            assert row[5] == 0.11

def test_postgres_api_cost_persistence(monkeypatch):
    import os
    import pytest
    import main
    from uuid import uuid4
    from postgres_database import get_postgres_connection

    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        pytest.skip("Requires explicit PostgreSQL integration testing")

    def verify_database(connection):
        database = connection.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        assert database == "agent_router_fresh_test", (
            "Unsafe integration test database"
        )

    with get_postgres_connection() as connection:
        verify_database(connection)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    attempted = []

    def fake_execute(provider, domain):
        attempted.append(provider)

        if provider == "apollo":
            raise RuntimeError("Simulated Apollo outage")

        return {"employee_count": 100}

    monkeypatch.setattr(
        main, "execute_live_provider", fake_execute
    )

    domain = f"postgres-cost-{uuid4().hex}.example.com"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": domain,
                    "need": ["employee_count"],
                    "max_cost": 0.11
                }
            )

            assert response.status_code == 200

            body = response.json()

            assert attempted == ["apollo", "pdl"]
            assert body["cost"] == 0.11
            assert body["provider"] == "pdl"
            assert body["original_provider"] == "apollo"
            assert body["fallback_used"] is True

        with get_postgres_connection() as connection:
            verify_database(connection)

            rows = connection.execute(
                """
                SELECT request_id, status, provider,
                       original_provider, fallback_used,
                       fallback_reason, cost
                FROM requests
                WHERE domain = %s
                """,
                (domain,),
            ).fetchall()

            assert len(rows) == 1

            row = rows[0]

            assert row[0] == body["request_id"]
            assert row[1] == "success"
            assert row[2] == "pdl"
            assert row[3] == "apollo"
            assert row[4] == 1
            assert row[5] == "provider_unavailable"
            assert float(row[6]) == 0.11

    finally:
        with get_postgres_connection() as connection:
            verify_database(connection)

            connection.execute(
                "DELETE FROM requests WHERE domain = %s",
                (domain,),
            )

        with get_postgres_connection() as connection:
            verify_database(connection)

            remaining = connection.execute(
                "SELECT COUNT(*) FROM requests WHERE domain = %s",
                (domain,),
            ).fetchone()[0]

            assert remaining == 0

def test_cumulative_provider_latency():
    from main import calculate_attempt_latency

    assert calculate_attempt_latency([]) == 0
    assert calculate_attempt_latency(["apollo"]) == 800
    assert calculate_attempt_latency(["hunter"]) == 1200
    assert calculate_attempt_latency(["pdl"]) == 1800
    assert calculate_attempt_latency(["apollo", "pdl"]) == 2600
    assert calculate_attempt_latency(["pdl", "apollo"]) == 2600
    assert calculate_attempt_latency(["apollo", "apollo"]) == 1600


def test_cumulative_provider_latency_budget():
    from main import can_attempt_provider_latency

    assert can_attempt_provider_latency("apollo", [], 800)
    assert not can_attempt_provider_latency("apollo", [], 799)

    assert can_attempt_provider_latency("pdl", ["apollo"], 2600)
    assert not can_attempt_provider_latency("pdl", ["apollo"], 2599)

    assert can_attempt_provider_latency("apollo", ["pdl"], 2600)
    assert not can_attempt_provider_latency("apollo", ["pdl"], 2599)

    assert can_attempt_provider_latency("pdl", ["apollo"], None)
    assert not can_attempt_provider_latency("unknown", [], None)
    assert not can_attempt_provider_latency("apollo", [], 0)

def test_cumulative_fallback_latency_enforcement(monkeypatch):
    import main

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    for primary, fallback, primary_cost in [
        ("apollo", "pdl", 0.03),
        ("pdl", "apollo", 0.08),
    ]:
        attempted = []

        monkeypatch.setattr(
            main, "choose_provider",
            lambda need: primary
        )

        def fake_execute(provider, domain):
            attempted.append(provider)

            if provider == primary:
                raise RuntimeError("Simulated provider failure")

            if provider == "apollo":
                return {
                    "organization": {
                        "employee_count": 100
                    }
                }

            return {"employee_count": 100}

        monkeypatch.setattr(
            main, "execute_live_provider", fake_execute
        )

        with TestClient(main.app) as client:
            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": "example.com",
                    "need": ["employee_count"],
                    "max_cost": 0.11,
                    "max_latency_ms": 2599
                }
            )

            assert response.status_code == 502
            assert attempted == [primary]
            assert response.json()["cost"] == primary_cost

            attempted.clear()

            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": "example.com",
                    "need": ["employee_count"],
                    "max_cost": 0.11,
                    "max_latency_ms": 2600
                }
            )

            assert response.status_code == 200
            assert attempted == [primary, fallback]
            assert response.json()["cost"] == 0.11
            assert response.json()["latency_ms"] == 2600

def test_actual_provider_latency_measurement(monkeypatch):
    import main

    clock = [1_000_000_000]

    monkeypatch.setattr(
        main.time,
        "perf_counter_ns",
        lambda: clock[0]
    )

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    for scenario, expected_status, expected_latency in [
        ("success", 200, 600),
        ("fallback_success", 200, 1000),
        ("double_failure", 502, 1000),
        ("unavailable", 502, 0),
    ]:
        monkeypatch.setattr(
            main, "is_live_provider",
            lambda provider: scenario != "unavailable"
        )

        def fake_execute(provider, domain):
            if provider == "apollo":
                clock[0] += 600_000_000

                if scenario != "success":
                    raise RuntimeError("Simulated failure")

                return {
                    "organization": {
                        "employee_count": 100
                    }
                }

            clock[0] += 400_000_000

            if scenario == "double_failure":
                raise RuntimeError("Simulated failure")

            return {"employee_count": 100}

        monkeypatch.setattr(
            main, "execute_live_provider", fake_execute
        )

        with TestClient(main.app) as client:
            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": "example.com",
                    "need": ["employee_count"],
                    "max_cost": 0.11
                }
            )

        assert response.status_code == expected_status
        assert (
            response.json()["actual_provider_latency_ms"]
            == expected_latency
        )

def test_provider_timeout_budget(monkeypatch):
    import main
    import pytest

    clock = [1_800_000_000]
    captured = []

    monkeypatch.setattr(
        main.time,
        "perf_counter_ns",
        lambda: clock[0]
    )

    def fake_provider(domain, timeout_seconds=10.0):
        captured.append(timeout_seconds)
        return {"employee_count": 100}

    for provider in ("hunter", "apollo", "pdl"):
        monkeypatch.setattr(
            main,
            f"call_{provider}",
            fake_provider
        )

    log_entry = {
        "_provider_started_ns": 1_000_000_000
    }

    for provider in ("hunter", "apollo", "pdl"):
        main.execute_provider_with_budget(
            provider,
            "example.com",
            log_entry,
            3000
        )

        assert captured[-1] == 2.2
        assert main.provider_timeout_context.get() is None

    main.execute_provider_with_budget(
        "apollo", "example.com", log_entry, 15000
    )

    assert captured[-1] == 10.0

    main.execute_provider_with_budget(
        "apollo", "example.com", log_entry, None
    )

    assert captured[-1] == 10.0

    previous_count = len(captured)

    with pytest.raises(TimeoutError):
        main.execute_provider_with_budget(
            "apollo", "example.com", log_entry, 800
        )

    assert len(captured) == previous_count

def test_expired_latency_budget_cost_protection(monkeypatch):
    import main

    clock = [1_000_000_000]

    monkeypatch.setattr(
        main.time,
        "perf_counter_ns",
        lambda: clock[0]
    )

    monkeypatch.setattr(
        main, "choose_provider",
        lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    scenarios = [
        (2600, True, 0, 502, 0.03, ["apollo"]),
        (2700, False, 0, 502, 0.03, ["apollo"]),
        (800, True, 1800, 200, 0.11, ["apollo", "pdl"]),
        (800, True, 1900, 502, 0.11, ["apollo", "pdl"]),
    ]

    for (
        primary_ms,
        primary_fails,
        fallback_ms,
        expected_status,
        expected_cost,
        expected_attempts,
    ) in scenarios:

        attempted = []

        def fake_execute(provider, domain):
            attempted.append(provider)

            if provider == "apollo":
                clock[0] += primary_ms * 1_000_000

                if primary_fails:
                    raise RuntimeError("Simulated provider failure")

                return {
                    "organization": {
                        "employee_count": 100
                    }
                }

            clock[0] += fallback_ms * 1_000_000

            return {"employee_count": 100}

        monkeypatch.setattr(
            main, "execute_live_provider", fake_execute
        )

        with TestClient(main.app) as client:
            response = client.post(
                "/enrich",
                headers={"x-api-key": main.ROUTER_API_KEY},
                json={
                    "domain": "example.com",
                    "need": ["employee_count"],
                    "max_cost": 0.11,
                    "max_latency_ms": 2600
                }
            )

        assert response.status_code == expected_status
        assert response.json()["cost"] == expected_cost
        assert attempted == expected_attempts

        assert (
            response.json()["actual_provider_latency_ms"]
            == primary_ms + fallback_ms
        )

import pytest


@pytest.mark.parametrize("engine", ["sqlite", "postgres"])
def test_actual_latency_database_persistence(monkeypatch, engine):
    import os
    import uuid
    import main
    from contextlib import nullcontext

    if engine == "postgres":
        if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
            pytest.skip("PostgreSQL integration not enabled")

        with main.get_postgres_connection() as connection:
            assert connection.execute(
                "SELECT current_database()"
            ).fetchone()[0] == "agent_router_fresh_test"

    monkeypatch.setattr(main, "DB_ENGINE", engine)

    monkeypatch.setattr(
        main, "choose_provider", lambda need: "apollo"
    )

    monkeypatch.setattr(
        main, "is_live_provider",
        lambda provider: provider in ("apollo", "pdl")
    )

    clock = [1_000_000_000]

    monkeypatch.setattr(
        main.time, "perf_counter_ns", lambda: clock[0]
    )

    placeholder = "%s" if engine == "postgres" else "?"

    def database():
        if engine == "postgres":
            return main.get_postgres_connection()
        return nullcontext(main.conn)

    headers = {"x-api-key": main.ROUTER_API_KEY}

    with TestClient(main.app) as client:
        for elapsed, expected_status in [(600, 200), (2600, 502)]:
            domain = f"latency-{uuid.uuid4().hex}.example.com"
            attempts = []

            def fake_execute(provider, domain):
                attempts.append(provider)
                clock[0] += elapsed * 1_000_000

                if expected_status == 502:
                    raise RuntimeError("Simulated provider failure")

                return {
                    "organization": {
                        "employee_count": 100
                    }
                }

            monkeypatch.setattr(
                main, "execute_live_provider", fake_execute
            )

            try:
                response = client.post(
                    "/enrich",
                    headers=headers,
                    json={
                        "domain": domain,
                        "need": ["employee_count"],
                        "max_cost": 0.11,
                        "max_latency_ms": 2600,
                    }
                )

                assert response.status_code == expected_status
                assert response.json()[
                    "actual_provider_latency_ms"
                ] == elapsed

                assert attempts == ["apollo"]

                with database() as connection:
                    row = connection.execute(
                        f"""
                        SELECT request_id,
                               actual_provider_latency_ms,
                               provider,
                               fallback_used,
                               cost
                        FROM requests
                        WHERE domain = {placeholder}
                        """,
                        (domain,)
                    ).fetchone()

                assert row is not None
                assert row[1] == elapsed
                assert row[2] == "apollo"
                assert not row[3]
                assert float(row[4]) == pytest.approx(0.03)

                history = client.get(
                    f"/requests/{row[0]}",
                    headers=headers
                )

                assert history.status_code == 200
                assert history.json()[
                    "actual_provider_latency_ms"
                ] == elapsed

            finally:
                with database() as connection:
                    connection.execute(
                        f"DELETE FROM requests WHERE domain = {placeholder}",
                        (domain,)
                    )
                    connection.commit()

def test_customer_identity_endpoint(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "system-identity-test-key"
    )

    customer = main.create_customer(
        "Frontend Authentication Test",
        monthly_limit=1000,
    )

    customer_id = customer["customer_id"]
    api_key = customer["api_key"]

    try:
        with TestClient(main.app) as client:
            response = client.get(
                "/auth/me",
                headers={"x-api-key": api_key},
            )

            assert response.status_code == 200
            assert response.json() == {
                "customer_id": customer_id,
                "name": "Frontend Authentication Test",
                "monthly_limit": 1000,
            }
            assert response.headers["cache-control"] == "no-store"

            response = client.get("/auth/me")
            assert response.status_code == 401

            response = client.get(
                "/auth/me",
                headers={"x-api-key": "invalid-key"},
            )
            assert response.status_code == 401

            response = client.get(
                "/auth/me",
                headers={
                    "x-api-key": "system-identity-test-key"
                },
            )
            assert response.status_code == 403

            main.conn.execute(
                "UPDATE customers SET active = 0 "
                "WHERE customer_id = ?",
                (customer_id,),
            )
            main.conn.commit()

            response = client.get(
                "/auth/me",
                headers={"x-api-key": api_key},
            )
            assert response.status_code == 401

    finally:
        for table in (
            "customer_rate_limits",
            "customer_usage",
            "customers",
        ):
            main.conn.execute(
                f"DELETE FROM {table} WHERE customer_id = ?",
                (customer_id,),
            )

        main.conn.commit()

def test_customer_usage_endpoint(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(
        main, "ROUTER_API_KEY", "system-usage-test-key"
    )

    customer = main.create_customer(
        "Frontend Usage Test",
        monthly_limit=5,
    )

    customer_id = customer["customer_id"]
    api_key = customer["api_key"]
    headers = {"x-api-key": api_key}

    try:
        with TestClient(main.app) as client:
            response = client.get(
                "/usage", headers=headers
            )

            assert response.status_code == 200
            assert response.json() == {
                "status": "ok",
                "monthly_limit": 5,
                "used_requests": 0,
                "remaining_requests": 5,
            }
            assert response.headers["cache-control"] == "no-store"

            main.consume_customer_usage(customer_id, 5)
            main.consume_customer_usage(customer_id, 5)

            response = client.get(
                "/usage", headers=headers
            )

            assert response.status_code == 200
            assert response.json() == {
                "status": "ok",
                "monthly_limit": 5,
                "used_requests": 2,
                "remaining_requests": 3,
            }

            for _ in range(3):
                main.consume_customer_usage(customer_id, 5)

            response = client.get(
                "/usage", headers=headers
            )

            assert response.status_code == 200
            assert response.json() == {
                "status": "ok",
                "monthly_limit": 5,
                "used_requests": 5,
                "remaining_requests": 0,
            }

            response = client.get("/usage")
            assert response.status_code == 401

            response = client.get(
                "/usage",
                headers={"x-api-key": "invalid-key"},
            )
            assert response.status_code == 401

            response = client.get(
                "/usage",
                headers={
                    "x-api-key": "system-usage-test-key"
                },
            )
            assert response.status_code == 403

            main.conn.execute(
                "UPDATE customers SET active = 0 "
                "WHERE customer_id = ?",
                (customer_id,),
            )
            main.conn.commit()

            response = client.get(
                "/usage", headers=headers
            )
            assert response.status_code == 401

    finally:
        for table in (
            "customer_rate_limits",
            "customer_usage",
            "customers",
        ):
            main.conn.execute(
                f"DELETE FROM {table} WHERE customer_id = ?",
                (customer_id,),
            )

        main.conn.commit()



def test_frontend_entrypoints(monkeypatch, tmp_path):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)

    html = "<html><body>Agent Router</body></html>"
    (tmp_path / "index.html").write_text(html, encoding="utf-8")
    (tmp_path / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        encoding="utf-8",
    )

    with TestClient(main.app) as client:
        for path in ("/", "/website", "/website/"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.text == html
            assert response.headers["cache-control"] == "no-cache"

        assert client.head("/").status_code == 200
        assert client.get("/favicon.svg").status_code == 200
        assert client.get("/health").status_code == 200

        for path in ("/.env", "/main.py", "/requests.db"):
            assert client.get(path).status_code == 404


def test_frontend_missing_build(monkeypatch, tmp_path):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)

    with TestClient(main.app) as client:
        response = client.get("/")
        assert response.status_code == 404
        assert response.json()["detail"] == "Frontend not built"

        assert client.get("/favicon.svg").status_code == 404
        assert client.get("/health").status_code == 200
