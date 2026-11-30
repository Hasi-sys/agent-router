import os
import time
import uuid
import psycopg

from postgres_database import (
    consume_postgres_rate_limit,
    cleanup_postgres_rate_limits,
)


DATABASE_URL = os.environ["DATABASE_URL"]

with psycopg.connect(DATABASE_URL) as conn:
    database_name = conn.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    if database_name != "agent_router_fresh_test":
        raise RuntimeError(
            "Safety check failed: incorrect test database"
        )

print("PASS: Correct test database confirmed")
CUSTOMER_ID = f"cleanup-test-{uuid.uuid4()}"
CUTOFF = ((int(time.time()) // 60) * 60) - 86400


with psycopg.connect(DATABASE_URL) as conn:
    database = conn.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    if database != "agent_router_fresh_test":
        raise RuntimeError("Unsafe test database target")

    print("PASS: Correct test database confirmed")

    try:
        for window in (CUTOFF - 60, CUTOFF, CUTOFF + 60):
            consume_postgres_rate_limit(
                conn, CUSTOMER_ID, window, 10
            )

        deleted = cleanup_postgres_rate_limits(
            conn, CUTOFF
        )

        assert deleted >= 1
        print("PASS: Expired records deleted")

        rows = conn.execute(
            """
            SELECT window_start, request_count
            FROM customer_rate_limits
            WHERE customer_id = %s
            ORDER BY window_start
            """,
            (CUSTOMER_ID,),
        ).fetchall()

        assert rows == [
            (CUTOFF, 1),
            (CUTOFF + 60, 1),
        ]

        print("PASS: Cutoff boundary preserved")
        print("PASS: Newer records preserved")

    finally:
        conn.rollback()

    print("PASS: Test transaction rolled back")

print("PASS: PostgreSQL rate limit cleanup")