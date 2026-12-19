import os
from uuid import uuid4

import pytest
import psycopg

from psycopg.conninfo import conninfo_to_dict
from postgres_database import get_postgres_connection


@pytest.fixture
def lead_connection():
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
            yield connection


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