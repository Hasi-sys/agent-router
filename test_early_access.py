import os
from uuid import uuid4

import pytest
import psycopg

from psycopg.conninfo import conninfo_to_dict
from postgres_database import get_postgres_connection


@pytest.fixture(autouse=True)
def reset_early_access_rate_records(monkeypatch):
    import main

    monkeypatch.setattr(
        main,
        "early_access_rate_records",
        {},
    )



@pytest.fixture
def lead_connection(request):
    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        pytest.skip("PostgreSQL integration not enabled")

    config = conninfo_to_dict(os.environ["DATABASE_URL"])

    if config.get("host") not in (
        "localhost", "127.0.0.1", "::1"
    ):
        pytest.fail("Unsafe database host")

    if config.get("hostaddr") not in ("127.0.0.1", "::1"):
        pytest.fail("Explicit loopback address required")

    if config.get("dbname") != "agent_router_fresh_test":
        pytest.fail("Unsafe database target")

    with get_postgres_connection() as connection:
        database = connection.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if database != "agent_router_fresh_test":
            pytest.fail("Incorrect integration database")

        with connection.transaction(force_rollback=True):
            if 'sample_early_access_leads' not in request.fixturenames:
                yield connection
                return

            connection.execute(
                'CREATE TEMP TABLE early_access_leads '
                '(LIKE public.early_access_leads INCLUDING ALL) '
                'ON COMMIT DROP'
            )

            class IsolatedLeads:
                """Route sample lead queries to a temporary table."""

                def transaction(self, *args, **kwargs):
                    return connection.transaction(*args, **kwargs)

                def execute(self, sql, *args, **kwargs):
                    if not isinstance(sql, str):
                        raise TypeError('Expected SQL text')

                    sql = sql.replace(
                        'public.early_access_leads',
                        'pg_temp.early_access_leads',
                    )

                    return connection.execute(sql, *args, **kwargs)

            yield IsolatedLeads()


def insert_lead(connection, **overrides):
    lead = {
        "lead_id": uuid4(),
        "full_name": "Test Customer",
        "email": f"test-{uuid4().hex}@example.com",
        "company_name": "Test Company",
        "use_case": "Automated business data enrichment",
    }

    lead.update(overrides)

    return connection.execute(
        """
        INSERT INTO public.early_access_leads (
            lead_id,
            full_name,
            email,
            company_name,
            use_case
        )
        VALUES (
            %(lead_id)s,
            %(full_name)s,
            %(email)s,
            %(company_name)s,
            %(use_case)s
        )
        RETURNING lead_id, status, created_at
        """,
        lead,
    ).fetchone()


def test_valid_early_access_lead(lead_connection):
    lead_id = uuid4()

    result = insert_lead(
        lead_connection,
        lead_id=lead_id,
    )

    assert result[0] == lead_id
    assert result[1] == "new"
    assert result[2] is not None
    assert result[2].tzinfo is not None


def test_duplicate_email_rejected(lead_connection):
    email = f"test-{uuid4().hex}@example.com"

    insert_lead(lead_connection, email=email)

    with pytest.raises(psycopg.errors.UniqueViolation):
        with lead_connection.transaction():
            insert_lead(lead_connection, email=email)


def test_case_insensitive_duplicate_rejected(lead_connection):
    email = f"test-{uuid4().hex}@example.com"

    insert_lead(lead_connection, email=email)

    with pytest.raises(psycopg.errors.UniqueViolation):
        with lead_connection.transaction():
            insert_lead(
                lead_connection,
                email=email.upper(),
            )


@pytest.mark.parametrize(
    "field,value",
    [
        ("full_name", ""),
        ("full_name", "A"),
        ("full_name", "   "),
        ("full_name", "A" * 101),
        ("email", ""),
        ("email", " test@example.com"),
        ("email", "A" * 255),
        ("company_name", ""),
        ("company_name", "   "),
        ("company_name", "A" * 151),
        ("use_case", "Short"),
        ("use_case", "A" * 2001),
    ],
)
def test_invalid_lead_fields_rejected(
    lead_connection,
    field,
    value,
):
    with pytest.raises(psycopg.errors.CheckViolation):
        with lead_connection.transaction():
            insert_lead(
                lead_connection,
                **{field: value},
            )


def test_invalid_lead_status_rejected(lead_connection):
    result = insert_lead(lead_connection)

    with pytest.raises(psycopg.errors.CheckViolation):
        with lead_connection.transaction():
            lead_connection.execute(
                """
                UPDATE public.early_access_leads
                SET status = %s
                WHERE lead_id = %s
                """,
                ("invalid_status", result[0]),
            )

def test_create_postgres_lead_success(lead_connection):
    from postgres_database import create_postgres_early_access_lead

    lead_id = uuid4()
    email = f"test-{uuid4().hex}@example.com"

    created = create_postgres_early_access_lead(
        lead_connection,
        lead_id,
        "Test Customer",
        email,
        "Test Company",
        "Automated business data enrichment",
    )

    assert created is True

    row = lead_connection.execute(
        """
        SELECT
            lead_id,
            full_name,
            email,
            company_name,
            use_case,
            status
        FROM public.early_access_leads
        WHERE lead_id = %s
        """,
        (lead_id,),
    ).fetchone()

    assert row == (
        lead_id,
        "Test Customer",
        email,
        "Test Company",
        "Automated business data enrichment",
        "new",
    )


def test_create_postgres_lead_duplicate(lead_connection):
    from postgres_database import create_postgres_early_access_lead

    email = f"test-{uuid4().hex}@example.com"

    first = create_postgres_early_access_lead(
        lead_connection,
        uuid4(),
        "First Customer",
        email,
        "First Company",
        "Business intelligence automation",
    )

    second = create_postgres_early_access_lead(
        lead_connection,
        uuid4(),
        "Second Customer",
        email,
        "Second Company",
        "Customer enrichment automation",
    )

    assert first is True
    assert second is False

    count = lead_connection.execute(
        """
        SELECT COUNT(*)
        FROM public.early_access_leads
        WHERE lower(email) = lower(%s)
        """,
        (email,),
    ).fetchone()[0]

    assert count == 1


def test_create_postgres_lead_preserves_original(
    lead_connection,
):
    from postgres_database import create_postgres_early_access_lead

    lead_id = uuid4()
    email = f"test-{uuid4().hex}@example.com"

    first = create_postgres_early_access_lead(
        lead_connection,
        lead_id,
        "Original Customer",
        email,
        "Original Company",
        "Original business enrichment request",
    )

    duplicate = create_postgres_early_access_lead(
        lead_connection,
        uuid4(),
        "Changed Customer",
        email.upper(),
        "Changed Company",
        "Changed business enrichment request",
    )

    assert first is True
    assert duplicate is False

    row = lead_connection.execute(
        """
        SELECT
            lead_id,
            full_name,
            email,
            company_name,
            use_case
        FROM public.early_access_leads
        WHERE lower(email) = lower(%s)
        """,
        (email,),
    ).fetchone()

    assert row == (
        lead_id,
        "Original Customer",
        email,
        "Original Company",
        "Original business enrichment request",
    )

def valid_early_access_payload():
    return {
        "full_name": "Test Customer",
        "email": "customer@example.com",
        "company_name": "Example Technologies",
        "use_case": "Automating business data enrichment",
    }


def test_early_access_valid_request():
    from main import EarlyAccessRequest

    payload = valid_early_access_payload()
    request = EarlyAccessRequest(**payload)

    assert request.model_dump() == payload


def test_early_access_strips_whitespace():
    from main import EarlyAccessRequest

    payload = valid_early_access_payload()

    request = EarlyAccessRequest(
        **{
            key: f"  {value}  "
            for key, value in payload.items()
        }
    )

    assert request.model_dump() == payload


def test_early_access_normalizes_email():
    from main import EarlyAccessRequest

    payload = valid_early_access_payload()
    payload["email"] = "CUSTOMER@EXAMPLE.COM"

    request = EarlyAccessRequest(**payload)

    assert request.email == "customer@example.com"


@pytest.mark.parametrize(
    "field,value",
    [
        ("full_name", ""),
        ("full_name", "A"),
        ("full_name", "   "),
        ("full_name", "A" * 101),
        ("email", ""),
        ("email", "invalid-email"),
        ("email", "customer@"),
        ("email", "@example.com"),
        ("email", "customer example.com"),
        ("email", "John <customer@example.com>"),
        ("email", "A" * 255),
        ("email", 12345),
        ("company_name", ""),
        ("company_name", "   "),
        ("company_name", "A" * 151),
        ("use_case", ""),
        ("use_case", "Short"),
        ("use_case", " " * 20),
        ("use_case", "A" * 2001),
    ],
)
def test_early_access_invalid_request(field, value):
    from main import EarlyAccessRequest
    from pydantic import ValidationError

    payload = valid_early_access_payload()
    payload[field] = value

    with pytest.raises(ValidationError) as exc:
        EarlyAccessRequest(**payload)

    assert any(
        error["loc"] == (field,)
        for error in exc.value.errors()
    )


@pytest.mark.parametrize(
    "field",
    [
        "full_name",
        "email",
        "company_name",
        "use_case",
    ],
)
def test_early_access_missing_required_field(field):
    from main import EarlyAccessRequest
    from pydantic import ValidationError

    payload = valid_early_access_payload()
    del payload[field]

    with pytest.raises(ValidationError) as exc:
        EarlyAccessRequest(**payload)

    assert any(
        error["loc"] == (field,)
        and error["type"] == "missing"
        for error in exc.value.errors()
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "converted"),
        ("lead_id", str(uuid4())),
        ("created_at", "2026-12-19"),
        ("admin", True),
        ("monthly_limit", 999999),
    ],
)
def test_early_access_forbids_extra_fields(field, value):
    from main import EarlyAccessRequest
    from pydantic import ValidationError

    payload = valid_early_access_payload()
    payload[field] = value

    with pytest.raises(ValidationError) as exc:
        EarlyAccessRequest(**payload)

    assert any(
        error["loc"] == (field,)
        and error["type"] == "extra_forbidden"
        for error in exc.value.errors()
    )

@pytest.fixture
def early_access_api(monkeypatch):
    import main
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient

    connection = MagicMock()
    connection_context = MagicMock()
    connection_context.__enter__.return_value = connection
    connection_context.__exit__.return_value = False

    get_connection = MagicMock(
        return_value=connection_context
    )

    create_lead = MagicMock(return_value=True)

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")

    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        get_connection,
    )

    monkeypatch.setattr(
        main,
        "create_postgres_early_access_lead",
        create_lead,
    )

    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        lambda client_ip: (True, 0),
    )

    client = TestClient(main.app)

    try:
        yield client, connection, get_connection, create_lead
    finally:
        client.close()


def test_early_access_api_success(early_access_api):
    from uuid import UUID

    client, connection, _, create_lead = early_access_api

    payload = valid_early_access_payload()

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["cache-control"] == "no-store"

    create_lead.assert_called_once()

    args, kwargs = create_lead.call_args

    assert args[0] is connection
    assert isinstance(kwargs["lead_id"], UUID)
    assert kwargs["full_name"] == payload["full_name"]
    assert kwargs["email"] == payload["email"]
    assert kwargs["company_name"] == payload["company_name"]
    assert kwargs["use_case"] == payload["use_case"]


def test_early_access_api_duplicate_response(early_access_api):
    client, _, _, create_lead = early_access_api

    payload = valid_early_access_payload()

    create_lead.return_value = True

    first = client.post(
        "/early-access",
        json=payload,
    )

    create_lead.return_value = False

    duplicate = client.post(
        "/early-access",
        json=payload,
    )

    assert first.status_code == 200
    assert duplicate.status_code == 200
    assert first.json() == duplicate.json()
    assert create_lead.call_count == 2


def test_early_access_api_invalid_email(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["email"] = "invalid-email"

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 422
    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_early_access_api_missing_fields(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    response = client.post(
        "/early-access",
        json={},
    )

    assert response.status_code == 422
    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_early_access_api_extra_fields(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["status"] = "converted"

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 422
    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_early_access_api_database_failure(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    get_connection.side_effect = psycopg.OperationalError(
        "Sensitive database connection details"
    )

    response = client.post(
        "/early-access",
        json=valid_early_access_payload(),
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Early access is temporarily unavailable"
    }

    assert "Sensitive" not in response.text
    create_lead.assert_not_called()


def test_early_access_api_insert_failure(early_access_api):
    client, _, _, create_lead = early_access_api

    create_lead.side_effect = psycopg.DatabaseError(
        "Internal PostgreSQL error"
    )

    response = client.post(
        "/early-access",
        json=valid_early_access_payload(),
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Early access is temporarily unavailable"
    }

    assert "PostgreSQL" not in response.text


def test_early_access_api_sqlite_unavailable(
    early_access_api,
    monkeypatch,
):
    import main

    client, _, get_connection, create_lead = early_access_api

    monkeypatch.setattr(main, "DB_ENGINE", "sqlite")

    response = client.post(
        "/early-access",
        json=valid_early_access_payload(),
    )

    assert response.status_code == 503
    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_early_access_api_private_response(early_access_api):
    client, _, _, _ = early_access_api

    payload = valid_early_access_payload()

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200

    data = response.json()

    assert set(data) == {"status", "message"}

    for value in payload.values():
        assert value not in response.text

    assert "lead_id" not in data
    assert "created_at" not in data

def test_early_access_api_postgres_integration(
    lead_connection,
    monkeypatch,
):
    import main
    from contextlib import contextmanager
    from fastapi.testclient import TestClient

    @contextmanager
    def test_connection():
        with lead_connection.transaction():
            yield lead_connection

    monkeypatch.setattr(main, "DB_ENGINE", "postgres")

    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        test_connection,
    )

    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        lambda client_ip: (True, 0),
    )

    email = f"integration-{uuid4().hex}@example.com"

    payload = {
        "full_name": "Integration Customer",
        "email": email.upper(),
        "company_name": "Integration Company",
        "use_case": "Automated business intelligence enrichment",
    }

    client = TestClient(main.app)

    try:
        first = client.post(
            "/early-access",
            json=payload,
        )

        assert first.status_code == 200
        assert first.json()["status"] == "ok"
        assert first.headers["cache-control"] == "no-store"

        row = lead_connection.execute(
            """
            SELECT
                lead_id,
                full_name,
                email,
                company_name,
                use_case,
                status,
                created_at
            FROM public.early_access_leads
            WHERE lower(email) = lower(%s)
            """,
            (email,),
        ).fetchone()

        assert row is not None
        assert row[0] is not None
        assert row[1] == "Integration Customer"
        assert row[2] == email
        assert row[3] == "Integration Company"
        assert row[4] == payload["use_case"]
        assert row[5] == "new"
        assert row[6] is not None

        original_id = row[0]

        duplicate_payload = {
            **payload,
            "email": email,
            "full_name": "Changed Customer",
            "company_name": "Changed Company",
            "use_case": "Changed business enrichment request",
        }

        second = client.post(
            "/early-access",
            json=duplicate_payload,
        )

        assert second.status_code == 200
        assert second.json() == first.json()

        rows = lead_connection.execute(
            """
            SELECT
                lead_id,
                full_name,
                company_name,
                use_case,
                status
            FROM public.early_access_leads
            WHERE lower(email) = lower(%s)
            """,
            (email,),
        ).fetchall()

        assert len(rows) == 1
        assert rows[0][0] == original_id
        assert rows[0][1] == "Integration Customer"
        assert rows[0][2] == "Integration Company"
        assert rows[0][3] == payload["use_case"]
        assert rows[0][4] == "new"

    finally:
        client.close()

@pytest.fixture
def early_access_limiter(monkeypatch):
    import main
    from types import SimpleNamespace

    clock = {"now": 1200}

    monkeypatch.setattr(
        main,
        "early_access_rate_records",
        {},
    )

    monkeypatch.setattr(
        main,
        "time",
        SimpleNamespace(
            monotonic=lambda: clock["now"]
        ),
    )

    return main, clock


def test_lead_rate_limit_allows_five(early_access_limiter):
    main, _ = early_access_limiter

    for _ in range(5):
        allowed, retry_after = (
            main.consume_early_access_rate_limit("192.0.2.1")
        )

        assert allowed is True
        assert retry_after == 600


def test_lead_rate_limit_blocks_sixth(early_access_limiter):
    main, _ = early_access_limiter

    for _ in range(5):
        main.consume_early_access_rate_limit("192.0.2.1")

    allowed, retry_after = (
        main.consume_early_access_rate_limit("192.0.2.1")
    )

    assert allowed is False
    assert retry_after == 600


def test_lead_rate_limit_separate_ips(early_access_limiter):
    main, _ = early_access_limiter

    for _ in range(5):
        main.consume_early_access_rate_limit("192.0.2.1")

    allowed, _ = main.consume_early_access_rate_limit(
        "192.0.2.2"
    )

    assert allowed is True


def test_lead_rate_limit_window_reset(early_access_limiter):
    main, clock = early_access_limiter

    for _ in range(5):
        main.consume_early_access_rate_limit("192.0.2.1")

    clock["now"] = 1800

    allowed, retry_after = (
        main.consume_early_access_rate_limit("192.0.2.1")
    )

    assert allowed is True
    assert retry_after == 600


def test_lead_rate_limit_retry_after(early_access_limiter):
    main, clock = early_access_limiter

    for _ in range(5):
        main.consume_early_access_rate_limit("192.0.2.1")

    clock["now"] = 1500

    allowed, retry_after = (
        main.consume_early_access_rate_limit("192.0.2.1")
    )

    assert allowed is False
    assert retry_after == 300


def test_lead_rate_limit_memory_bound(
    early_access_limiter,
    monkeypatch,
):
    main, _ = early_access_limiter

    monkeypatch.setattr(
        main,
        "EARLY_ACCESS_MAX_ENTRIES",
        2,
    )

    main.consume_early_access_rate_limit("192.0.2.1")
    main.consume_early_access_rate_limit("192.0.2.2")

    allowed, _ = main.consume_early_access_rate_limit(
        "192.0.2.3"
    )

    assert allowed is False
    assert len(main.early_access_rate_records) == 2


def test_lead_rate_limit_expired_records(
    early_access_limiter,
    monkeypatch,
):
    main, clock = early_access_limiter

    monkeypatch.setattr(
        main,
        "EARLY_ACCESS_MAX_ENTRIES",
        2,
    )

    main.consume_early_access_rate_limit("192.0.2.1")
    main.consume_early_access_rate_limit("192.0.2.2")

    clock["now"] = 1800

    allowed, _ = main.consume_early_access_rate_limit(
        "192.0.2.3"
    )

    assert allowed is True
    assert len(main.early_access_rate_records) == 1
    assert "192.0.2.1" not in main.early_access_rate_records
    assert "192.0.2.2" not in main.early_access_rate_records


def test_lead_rate_limit_concurrent_requests(
    early_access_limiter,
):
    from concurrent.futures import ThreadPoolExecutor

    main, _ = early_access_limiter

    def submit(_):
        allowed, _ = main.consume_early_access_rate_limit(
            "192.0.2.1"
        )
        return allowed

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(submit, range(20)))

    assert results.count(True) == 5
    assert results.count(False) == 15


def test_lead_rate_limit_global_isolation(
    early_access_limiter,
    monkeypatch,
):
    main, _ = early_access_limiter

    monkeypatch.setattr(main, "ip_rate_limit_records", {})

    for _ in range(10):
        main.consume_early_access_rate_limit("192.0.2.1")

    assert main.ip_rate_limit_records == {}

def test_lead_http_rate_limit_blocks_sixth(
    early_access_api,
    early_access_limiter,
):
    client, _, _, create_lead = early_access_api

    payload = valid_early_access_payload()

    for _ in range(5):
        response = client.post(
            "/early-access",
            json=payload,
        )

        assert response.status_code == 200

    blocked = client.post(
        "/early-access",
        json=payload,
    )

    assert blocked.status_code == 429
    assert blocked.json() == {
        "detail": (
            "Too many early access requests. "
            "Please try again later."
        )
    }

    assert create_lead.call_count == 5


def test_lead_http_rate_limit_retry_header(
    early_access_api,
    early_access_limiter,
):
    client, _, _, _ = early_access_api
    _, clock = early_access_limiter

    payload = valid_early_access_payload()

    for _ in range(5):
        client.post("/early-access", json=payload)

    clock["now"] = 1500

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "300"
    assert response.headers["cache-control"] == "no-store"


def test_lead_http_rate_limit_security_headers(
    early_access_api,
    early_access_limiter,
):
    client, _, _, _ = early_access_api

    payload = valid_early_access_payload()

    for _ in range(5):
        client.post("/early-access", json=payload)

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 429

    assert response.headers[
        "x-content-type-options"
    ] == "nosniff"

    assert response.headers[
        "x-frame-options"
    ] == "DENY"

    assert response.headers[
        "referrer-policy"
    ] == "no-referrer"


def test_lead_http_rate_limit_invalid_submissions(
    early_access_api,
    early_access_limiter,
):
    client, _, get_connection, create_lead = early_access_api

    for _ in range(5):
        response = client.post(
            "/early-access",
            json={},
        )

        assert response.status_code == 422

    blocked = client.post(
        "/early-access",
        json={},
    )

    assert blocked.status_code == 429

    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_lead_http_rate_limit_window_reset(
    early_access_api,
    early_access_limiter,
):
    client, _, _, create_lead = early_access_api
    _, clock = early_access_limiter

    payload = valid_early_access_payload()

    for _ in range(5):
        client.post("/early-access", json=payload)

    blocked = client.post(
        "/early-access",
        json=payload,
    )

    assert blocked.status_code == 429

    clock["now"] = 1800

    allowed = client.post(
        "/early-access",
        json=payload,
    )

    assert allowed.status_code == 200
    assert create_lead.call_count == 6


def test_lead_http_rate_limit_preserves_other_routes(
    early_access_api,
    early_access_limiter,
):
    client, _, _, _ = early_access_api

    payload = valid_early_access_payload()

    for _ in range(5):
        client.post("/early-access", json=payload)

    blocked = client.post(
        "/early-access",
        json=payload,
    )

    assert blocked.status_code == 429

    response = client.get("/version")

    assert response.status_code == 200
    assert "version" in response.json()


def test_lead_http_rate_limit_duplicate_submissions(
    early_access_api,
    early_access_limiter,
):
    client, _, get_connection, create_lead = early_access_api

    create_lead.return_value = False

    payload = valid_early_access_payload()

    for _ in range(5):
        response = client.post(
            "/early-access",
            json=payload,
        )

        assert response.status_code == 200

    blocked = client.post(
        "/early-access",
        json=payload,
    )

    assert blocked.status_code == 429
    assert get_connection.call_count == 5
    assert create_lead.call_count == 5

def test_honeypot_missing_field_allowed(early_access_api):
    client, _, _, create_lead = early_access_api

    payload = valid_early_access_payload()

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200
    create_lead.assert_called_once()


def test_honeypot_empty_field_allowed(early_access_api):
    client, _, _, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["website"] = ""

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200
    create_lead.assert_called_once()


def test_honeypot_whitespace_allowed(early_access_api):
    client, _, _, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["website"] = "   "

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200
    create_lead.assert_called_once()


def test_honeypot_blocks_bot_submission(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["website"] = "https://example.com"

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["cache-control"] == "no-store"

    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_honeypot_identical_confirmation(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()

    legitimate = client.post(
        "/early-access",
        json=payload,
    )

    payload["website"] = "automated-submission"

    suspected_bot = client.post(
        "/early-access",
        json=payload,
    )

    assert legitimate.status_code == 200
    assert suspected_bot.status_code == 200
    assert legitimate.json() == suspected_bot.json()

    assert get_connection.call_count == 1
    assert create_lead.call_count == 1


def test_honeypot_excluded_from_model_output():
    from main import EarlyAccessRequest

    payload = valid_early_access_payload()
    payload["website"] = "hidden-field-value"

    request = EarlyAccessRequest(**payload)

    assert "website" not in request.model_dump()


def test_honeypot_rejects_oversized_field(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["website"] = "A" * 501

    response = client.post(
        "/early-access",
        json=payload,
    )

    assert response.status_code == 422

    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_honeypot_still_rate_limited(
    early_access_api,
    early_access_limiter,
):
    client, _, get_connection, create_lead = early_access_api

    payload = valid_early_access_payload()
    payload["website"] = "automated-submission"

    for _ in range(5):
        response = client.post(
            "/early-access",
            json=payload,
        )

        assert response.status_code == 200

    blocked = client.post(
        "/early-access",
        json=payload,
    )

    assert blocked.status_code == 429

    get_connection.assert_not_called()
    create_lead.assert_not_called()

def test_body_limit_normal_submission(early_access_api):
    client, _, _, create_lead = early_access_api

    response = client.post(
        "/early-access",
        json=valid_early_access_payload(),
    )

    assert response.status_code == 200
    create_lead.assert_called_once()


def test_body_limit_exact_boundary(early_access_api):
    import json

    client, _, _, create_lead = early_access_api

    body = json.dumps(
        valid_early_access_payload()
    ).encode("utf-8")

    body = body.ljust(16384, b" ")

    assert len(body) == 16384

    response = client.post(
        "/early-access",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 200
    create_lead.assert_called_once()


def test_body_limit_one_byte_over(early_access_api):
    client, _, get_connection, create_lead = early_access_api

    response = client.post(
        "/early-access",
        content=b"A" * 16385,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413

    assert response.json() == {
        "detail": "Request body too large"
    }

    get_connection.assert_not_called()
    create_lead.assert_not_called()


def test_body_limit_security_headers(early_access_api):
    client, _, _, _ = early_access_api

    response = client.post(
        "/early-access",
        content=b"A" * 20000,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


def run_body_limit_middleware(
    chunks,
    headers=None,
    path="/early-access",
):
    import asyncio
    from main import EarlyAccessBodyLimitMiddleware

    messages = []
    received_body = []
    pending_chunks = list(chunks)

    async def receive():
        if not pending_chunks:
            return {"type": "http.disconnect"}

        chunk = pending_chunks.pop(0)

        return {
            "type": "http.request",
            "body": chunk,
            "more_body": bool(pending_chunks),
        }

    async def send(message):
        messages.append(message)

    async def downstream(scope, receive, send):
        while True:
            message = await receive()

            if message["type"] == "http.disconnect":
                break

            received_body.append(
                message.get("body", b"")
            )

            if not message.get("more_body", False):
                break

        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [],
        })

        await send({
            "type": "http.response.body",
            "body": b"OK",
        })

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": headers or [],
    }

    middleware = EarlyAccessBodyLimitMiddleware(
        downstream
    )

    asyncio.run(middleware(scope, receive, send))

    status = next(
        message["status"]
        for message in messages
        if message["type"] == "http.response.start"
    )

    return status, b"".join(received_body)


def test_body_limit_missing_content_length():
    status, received = run_body_limit_middleware(
        [b"A" * 16385]
    )

    assert status == 413
    assert received == b""


def test_body_limit_oversized_chunks():
    status, received = run_body_limit_middleware(
        [
            b"A" * 8000,
            b"B" * 8000,
            b"C" * 1000,
        ]
    )

    assert status == 413
    assert received == b""


def test_body_limit_inaccurate_content_length():
    status, received = run_body_limit_middleware(
        [b"A" * 20000],
        headers=[
            (b"content-length", b"100"),
        ],
    )

    assert status == 413
    assert received == b""


def test_body_limit_other_routes_unaffected():
    body = b"A" * 20000

    status, received = run_body_limit_middleware(
        [body],
        path="/enrich",
    )

    assert status == 200
    assert received == body

@pytest.fixture
def sample_early_access_leads(lead_connection):
    from datetime import datetime, timezone, timedelta

    existing = lead_connection.execute(
        "SELECT COUNT(*) FROM public.early_access_leads"
    ).fetchone()[0]

    if existing != 0:
        pytest.fail("Expected an empty isolated lead test table")

    statuses = [
        "new",
        "contacted",
        "qualified",
        "converted",
        "rejected",
    ]

    leads = []
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    for index, status in enumerate(statuses):
        lead_id = uuid4()
        email = f"lead-{uuid4().hex}@example.com"

        lead_connection.execute(
            """
            INSERT INTO public.early_access_leads (
                lead_id,
                full_name,
                email,
                company_name,
                use_case,
                status,
                created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                lead_id,
                f"Test Customer {index}",
                email,
                f"Test Company {index}",
                "Automated business data enrichment",
                status,
                start + timedelta(minutes=index),
            ),
        )

        leads.append((lead_id, email, status))

    return leads


def test_admin_leads_retrieval(
    lead_connection,
    sample_early_access_leads,
):
    from postgres_database import get_postgres_early_access_leads

    rows = get_postgres_early_access_leads(
        lead_connection,
        "system",
    )

    assert len(rows) == 5

    expected = list(reversed(sample_early_access_leads))

    for row, lead in zip(rows, expected):
        assert row[0] == lead[0]
        assert row[2] == lead[1]
        assert row[5] == lead[2]
        assert row[6] is not None


@pytest.mark.parametrize(
    "auth_type",
    ["customer", "anonymous", "", None],
)
def test_admin_leads_rejects_unauthorized(
    lead_connection,
    auth_type,
):
    from postgres_database import get_postgres_early_access_leads

    with pytest.raises(PermissionError):
        get_postgres_early_access_leads(
            lead_connection,
            auth_type,
        )


@pytest.mark.parametrize(
    "status",
    [
        "new",
        "contacted",
        "qualified",
        "converted",
        "rejected",
    ],
)
def test_admin_leads_status_filter(
    lead_connection,
    sample_early_access_leads,
    status,
):
    from postgres_database import get_postgres_early_access_leads

    rows = get_postgres_early_access_leads(
        lead_connection,
        "system",
        status=status,
    )

    assert len(rows) == 1
    assert rows[0][5] == status


def test_admin_leads_invalid_status(lead_connection):
    from postgres_database import get_postgres_early_access_leads

    with pytest.raises(ValueError):
        get_postgres_early_access_leads(
            lead_connection,
            "system",
            status="invalid",
        )


def test_admin_leads_pagination(
    lead_connection,
    sample_early_access_leads,
):
    from postgres_database import get_postgres_early_access_leads

    first_page = get_postgres_early_access_leads(
        lead_connection,
        "system",
        limit=2,
        offset=0,
    )

    second_page = get_postgres_early_access_leads(
        lead_connection,
        "system",
        limit=2,
        offset=2,
    )

    third_page = get_postgres_early_access_leads(
        lead_connection,
        "system",
        limit=2,
        offset=4,
    )

    assert len(first_page) == 2
    assert len(second_page) == 2
    assert len(third_page) == 1

    combined = first_page + second_page + third_page

    expected_ids = [
        lead[0]
        for lead in reversed(sample_early_access_leads)
    ]

    assert [row[0] for row in combined] == expected_ids


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_admin_leads_invalid_limit(
    lead_connection,
    limit,
):
    from postgres_database import get_postgres_early_access_leads

    with pytest.raises(ValueError):
        get_postgres_early_access_leads(
            lead_connection,
            "system",
            limit=limit,
        )


def test_admin_leads_negative_offset(lead_connection):
    from postgres_database import get_postgres_early_access_leads

    with pytest.raises(ValueError):
        get_postgres_early_access_leads(
            lead_connection,
            "system",
            offset=-1,
        )


def test_admin_leads_empty_page(
    lead_connection,
    sample_early_access_leads,
):
    from postgres_database import get_postgres_early_access_leads

    rows = get_postgres_early_access_leads(
        lead_connection,
        "system",
        limit=25,
        offset=100,
    )

    assert rows == []


def test_admin_leads_newest_first(
    lead_connection,
    sample_early_access_leads,
):
    from postgres_database import get_postgres_early_access_leads

    rows = get_postgres_early_access_leads(
        lead_connection,
        "system",
    )

    timestamps = [row[6] for row in rows]

    assert timestamps == sorted(
        timestamps,
        reverse=True,
    )


@pytest.fixture
def admin_leads_api(early_access_api, monkeypatch):
    import main
    from unittest.mock import MagicMock

    client, connection, get_connection, _ = early_access_api

    admin_key = "test-system-admin-key"
    customer_key = "test-active-customer-key"
    inactive_key = "test-inactive-customer-key"

    monkeypatch.setattr(
        main,
        "ROUTER_API_KEY",
        admin_key,
    )

    def lookup_customer(connection, api_key_hash):
        if api_key_hash == main.hash_api_key(customer_key):
            return (
                "test-customer-id",
                "Test Customer",
                100,
                1,
            )

        if api_key_hash == main.hash_api_key(inactive_key):
            return (
                "inactive-customer-id",
                "Inactive Customer",
                100,
                0,
            )

        return None

    monkeypatch.setattr(
        main,
        "get_postgres_customer_by_api_key_hash",
        lookup_customer,
    )

    monkeypatch.setattr(
        main,
        "enforce_customer_rate_limit",
        lambda customer_id: 1,
    )

    get_leads = MagicMock(return_value=[])

    monkeypatch.setattr(
        main,
        "get_postgres_early_access_leads",
        get_leads,
    )

    return {
        "client": client,
        "connection": connection,
        "get_connection": get_connection,
        "get_leads": get_leads,
        "admin_key": admin_key,
        "customer_key": customer_key,
        "inactive_key": inactive_key,
    }


def test_admin_api_leads_success(admin_leads_api):
    from datetime import datetime, timezone

    data = admin_leads_api

    lead_id = uuid4()
    created_at = datetime.now(timezone.utc)

    data["get_leads"].return_value = [
        (
            lead_id,
            "Test Prospect",
            "prospect@example.com",
            "Example Company",
            "Automated business data enrichment",
            "new",
            created_at,
        )
    ]

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "ok"
    assert body["count"] == 1
    assert body["limit"] == 25
    assert body["offset"] == 0

    assert body["leads"] == [
        {
            "lead_id": str(lead_id),
            "full_name": "Test Prospect",
            "email": "prospect@example.com",
            "company_name": "Example Company",
            "use_case": "Automated business data enrichment",
            "status": "new",
            "created_at": created_at.isoformat(),
        }
    ]

    data["get_leads"].assert_called_once_with(
        data["connection"],
        auth_type="system",
        limit=25,
        offset=0,
        status=None,
    )


def test_admin_api_leads_missing_key(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access"
    )

    assert response.status_code == 401
    data["get_leads"].assert_not_called()


def test_admin_api_leads_invalid_key(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": "invalid-test-key"},
    )

    assert response.status_code == 401
    data["get_leads"].assert_not_called()


def test_admin_api_leads_customer_forbidden(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["customer_key"]},
    )

    assert response.status_code == 403

    assert response.json() == {
        "detail": "System administrator access required"
    }

    data["get_leads"].assert_not_called()


def test_admin_api_leads_inactive_customer(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["inactive_key"]},
    )

    assert response.status_code == 401
    data["get_leads"].assert_not_called()


def test_admin_api_leads_cache_protection(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


def test_admin_api_leads_empty_results(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 200

    assert response.json() == {
        "status": "ok",
        "count": 0,
        "limit": 25,
        "offset": 0,
        "leads": [],
    }


def test_admin_api_leads_pagination_filter(admin_leads_api):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        params={
            "limit": 10,
            "offset": 20,
            "status": "qualified",
        },
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 200

    data["get_leads"].assert_called_once_with(
        data["connection"],
        auth_type="system",
        limit=10,
        offset=20,
        status="qualified",
    )

    body = response.json()

    assert body["limit"] == 10
    assert body["offset"] == 20


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": -1},
        {"offset": -1},
        {"status": "invalid"},
        {"limit": "invalid"},
    ],
)
def test_admin_api_leads_invalid_parameters(
    admin_leads_api,
    params,
):
    data = admin_leads_api

    response = data["client"].get(
        "/admin/early-access",
        params=params,
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 422
    data["get_leads"].assert_not_called()


def test_admin_api_leads_database_failure(admin_leads_api):
    data = admin_leads_api

    data["get_connection"].side_effect = (
        psycopg.OperationalError(
            "Sensitive database connection information"
        )
    )

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Lead retrieval is temporarily unavailable"
    }

    assert "Sensitive" not in response.text
    data["get_leads"].assert_not_called()


def test_admin_api_leads_query_failure(admin_leads_api):
    data = admin_leads_api

    data["get_leads"].side_effect = psycopg.DatabaseError(
        "Internal PostgreSQL query details"
    )

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Lead retrieval is temporarily unavailable"
    }

    assert "PostgreSQL" not in response.text


def test_admin_api_leads_sqlite_unavailable(
    admin_leads_api,
    monkeypatch,
):
    import main

    data = admin_leads_api

    monkeypatch.setattr(main, "DB_ENGINE", "sqlite")

    response = data["client"].get(
        "/admin/early-access",
        headers={"x-api-key": data["admin_key"]},
    )

    assert response.status_code == 503
    data["get_leads"].assert_not_called()

@pytest.fixture
def admin_postgres_api(
    lead_connection,
    monkeypatch,
):
    import main
    from contextlib import contextmanager
    from fastapi.testclient import TestClient

    admin_key = f"test-admin-{uuid4().hex}"

    @contextmanager
    def test_connection():
        with lead_connection.transaction():
            yield lead_connection

    monkeypatch.setattr(
        main,
        "DB_ENGINE",
        "postgres",
    )

    monkeypatch.setattr(
        main,
        "ROUTER_API_KEY",
        admin_key,
    )

    monkeypatch.setattr(
        main,
        "get_postgres_connection",
        test_connection,
    )

    monkeypatch.setattr(
        main,
        "consume_ip_rate_limit",
        lambda client_ip: (True, 0),
    )

    monkeypatch.setattr(
        main,
        "enforce_customer_rate_limit",
        lambda customer_id: None,
    )

    client = TestClient(main.app)

    try:
        yield client, admin_key
    finally:
        client.close()


def test_admin_http_postgres_retrieval(
    admin_postgres_api,
    sample_early_access_leads,
):
    from datetime import datetime

    client, admin_key = admin_postgres_api

    response = client.get(
        "/admin/early-access",
        headers={"x-api-key": admin_key},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"

    data = response.json()

    assert data["status"] == "ok"
    assert data["count"] == 5
    assert data["limit"] == 25
    assert data["offset"] == 0
    assert len(data["leads"]) == 5

    expected = list(reversed(sample_early_access_leads))

    for index, (lead, original) in enumerate(
        zip(data["leads"], expected, strict=True)
    ):
        original_index = 4 - index

        assert lead["lead_id"] == str(original[0])
        assert lead["email"] == original[1]
        assert lead["status"] == original[2]

        assert lead["full_name"] == (
            f"Test Customer {original_index}"
        )

        assert lead["company_name"] == (
            f"Test Company {original_index}"
        )

        assert lead["use_case"] == (
            "Automated business data enrichment"
        )

        created_at = datetime.fromisoformat(
            lead["created_at"]
        )

        assert created_at.tzinfo is not None

    assert admin_key not in response.text


def test_admin_http_postgres_status_filter(
    admin_postgres_api,
    sample_early_access_leads,
):
    client, admin_key = admin_postgres_api

    response = client.get(
        "/admin/early-access",
        headers={"x-api-key": admin_key},
        params={"status": "qualified"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "ok"
    assert data["count"] == 1
    assert len(data["leads"]) == 1

    lead = data["leads"][0]
    expected = sample_early_access_leads[2]

    assert lead["lead_id"] == str(expected[0])
    assert lead["email"] == expected[1]
    assert lead["status"] == "qualified"


def test_admin_http_postgres_pagination(
    admin_postgres_api,
    sample_early_access_leads,
):
    client, admin_key = admin_postgres_api

    response = client.get(
        "/admin/early-access",
        headers={"x-api-key": admin_key},
        params={
            "limit": 2,
            "offset": 1,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "ok"
    assert data["count"] == 2
    assert data["limit"] == 2
    assert data["offset"] == 1
    assert len(data["leads"]) == 2

    expected = list(
        reversed(sample_early_access_leads)
    )[1:3]

    actual_ids = [
        lead["lead_id"]
        for lead in data["leads"]
    ]

    expected_ids = [
        str(lead[0])
        for lead in expected
    ]

    assert actual_ids == expected_ids


def test_admin_http_postgres_customer_forbidden(
    admin_postgres_api,
    lead_connection,
    sample_early_access_leads,
):
    import main
    from datetime import datetime, timezone
    from postgres_database import create_postgres_customer

    client, _ = admin_postgres_api

    customer_key = f"test-customer-{uuid4().hex}"
    customer_id = str(uuid4())

    create_postgres_customer(
        lead_connection,
        customer_id=customer_id,
        name="Integration Test Customer",
        api_key_hash=main.hash_api_key(customer_key),
        created_at=datetime.now(timezone.utc).isoformat(),
        monthly_limit=100,
    )

    response = client.get(
        "/admin/early-access",
        headers={"x-api-key": customer_key},
    )

    assert response.status_code == 403

    assert response.json() == {
        "detail": "System administrator access required"
    }

    assert customer_key not in response.text

    for lead_id, email, _ in sample_early_access_leads:
        assert email not in response.text
        assert str(lead_id) not in response.text


def test_admin_http_postgres_invalid_key(
    admin_postgres_api,
    sample_early_access_leads,
):
    client, _ = admin_postgres_api

    invalid_key = f"invalid-{uuid4().hex}"

    response = client.get(
        "/admin/early-access",
        headers={"x-api-key": invalid_key},
    )

    assert response.status_code == 401

    assert response.json() == {
        "detail": "Invalid or missing API key"
    }

    assert invalid_key not in response.text

    for lead_id, email, _ in sample_early_access_leads:
        assert email not in response.text
        assert str(lead_id) not in response.text