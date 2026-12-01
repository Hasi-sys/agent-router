from datetime import datetime, timezone
from uuid import uuid4

from postgres_database import (
    get_postgres_connection,
    save_postgres_request,
)


def verify_database(connection):
    database = connection.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    if database != "agent_router_fresh_test":
        raise RuntimeError("Unsafe verification database")

    return database


def main():
    scenarios = [
        ("error", "apollo", "apollo", 0.00),
        ("error", "apollo", "apollo", 0.03),
        ("error", "hunter", "hunter", 0.05),
        ("error", "pdl", "pdl", 0.08),
        ("success", "pdl", "apollo", 0.11),
        ("error", "pdl", "apollo", 0.11),
    ]

    request_ids = []
    expected_records = {}

    try:
        with get_postgres_connection() as connection:
            database = verify_database(connection)

            print(f"PASS: Safe test database: {database}")

            for status, provider, original, cost in scenarios:
                request_id = str(uuid4())
                request_ids.append(request_id)

                fallback_used = provider != original

                entry = {
                    "request_id": request_id,
                    "customer_id": None,
                    "domain": "cost-test.example.com",
                    "need": (
                        ["verified_email"]
                        if provider == "hunter"
                        else ["employee_count"]
                    ),
                    "max_cost": 0.11,
                    "max_latency_ms": None,
                    "status": status,
                    "reason": (
                        "provider_unavailable"
                        if status == "error"
                        else None
                    ),
                    "provider": provider,
                    "original_provider": original,
                    "fallback_used": fallback_used,
                    "fallback_reason": (
                        "provider_unavailable"
                        if fallback_used
                        else None
                    ),
                    "cost": cost,
                    "latency_ms": None,
                    "result": None,
                    "created_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                }

                save_postgres_request(connection, entry)

                expected_records[request_id] = (
                    status,
                    provider,
                    original,
                    int(fallback_used),
                    cost,
                )

        print("PASS: PostgreSQL transaction committed")

        with get_postgres_connection() as connection:
            verify_database(connection)

            for request_id, expected in expected_records.items():
                row = connection.execute(
                    """
                    SELECT status, provider, original_provider,
                           fallback_used, cost
                    FROM requests
                    WHERE request_id = %s
                    """,
                    (request_id,),
                ).fetchone()

                assert row is not None
                assert tuple(row[:4]) == expected[:4]
                assert float(row[4]) == expected[4]

                print(
                    f"PASS: {expected[0]} "
                    f"{expected[2]} -> {expected[1]} "
                    f"cost=${expected[4]:.2f}"
                )

        print("PASS: Durable cost persistence verified")

    finally:
        if request_ids:
            with get_postgres_connection() as connection:
                verify_database(connection)

                for request_id in request_ids:
                    connection.execute(
                        "DELETE FROM requests WHERE request_id = %s",
                        (request_id,),
                    )

            with get_postgres_connection() as connection:
                verify_database(connection)

                for request_id in request_ids:
                    row = connection.execute(
                        """
                        SELECT COUNT(*) FROM requests
                        WHERE request_id = %s
                        """,
                        (request_id,),
                    ).fetchone()

                    assert row[0] == 0

            print("PASS: Temporary test records removed")

    print("PASS: PostgreSQL cost persistence verification")


if __name__ == "__main__":
    main()