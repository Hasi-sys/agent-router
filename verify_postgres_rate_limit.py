import os
import time
import uuid
import psycopg

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from postgres_database import consume_postgres_rate_limit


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

CUSTOMER_ID = f"rate-limit-test-{uuid.uuid4()}"
WINDOW_START = (int(time.time()) // 60) * 60

REQUEST_LIMIT = 5
TOTAL_REQUESTS = 20

barrier = Barrier(TOTAL_REQUESTS)


def send_request():
    with psycopg.connect(DATABASE_URL) as conn:
        barrier.wait(timeout=30)

        return consume_postgres_rate_limit(
            conn,
            CUSTOMER_ID,
            WINDOW_START,
            REQUEST_LIMIT,
        )


try:
    with ThreadPoolExecutor(
        max_workers=TOTAL_REQUESTS
    ) as executor:
        results = list(
            executor.map(
                lambda _: send_request(),
                range(TOTAL_REQUESTS),
            )
        )

    accepted = [r for r in results if r is not None]
    rejected = [r for r in results if r is None]

    assert len(accepted) == 5
    print("PASS: Exactly five requests accepted")

    assert len(rejected) == 15
    print("PASS: Fifteen excess requests rejected")

    assert sorted(accepted) == [1, 2, 3, 4, 5]
    print("PASS: No duplicate counter values")

    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            """
            SELECT request_count
            FROM customer_rate_limits
            WHERE customer_id = %s
            AND window_start = %s
            """,
            (CUSTOMER_ID, WINDOW_START),
        ).fetchone()

        assert row is not None
        assert row[0] == REQUEST_LIMIT

    print("PASS: Database counter remains within limit")

finally:
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            """
            DELETE FROM customer_rate_limits
            WHERE customer_id = %s
            """,
            (CUSTOMER_ID,),
        )

    print("PASS: Test data cleaned up")

print("PASS: PostgreSQL concurrent rate limiting")