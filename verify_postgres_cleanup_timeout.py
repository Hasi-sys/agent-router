import os
import time

import psycopg

from postgres_database import cleanup_postgres_rate_limits


database_url = os.environ["DATABASE_URL"]

with psycopg.connect(database_url) as blocker:
    with psycopg.connect(database_url) as worker:

        for connection in (blocker, worker):
            database_name = connection.execute(
                "SELECT current_database()"
            ).fetchone()[0]

            if database_name != "agent_router_fresh_test":
                raise RuntimeError("Incorrect test database")

        print("PASS: Correct test database confirmed")

        try:
            blocker.execute(
                """
                LOCK TABLE customer_rate_limits
                IN ACCESS EXCLUSIVE MODE
                """
            )

            print("PASS: Database lock acquired")

            started = time.monotonic()

            try:
                cleanup_postgres_rate_limits(
                    worker, int(time.time())
                )
            except psycopg.errors.LockNotAvailable:
                elapsed = time.monotonic() - started

                assert 2.5 <= elapsed < 8

                print("PASS: PostgreSQL lock timeout enforced")
                print(f"Timeout duration: {elapsed:.2f} seconds")
            else:
                raise AssertionError(
                    "Expected PostgreSQL lock timeout"
                )

        finally:
            worker.rollback()
            blocker.rollback()

        print("PASS: Test transactions rolled back")

        assert worker.execute(
            "SELECT 1"
        ).fetchone()[0] == 1

        print("PASS: Database connection remains usable")
        print("PASS: PostgreSQL cleanup timeout protection")

with psycopg.connect(database_url) as connection:
    database_name = connection.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    if database_name != "agent_router_fresh_test":
        raise RuntimeError("Incorrect test database")

    try:
        cleanup_postgres_rate_limits(connection, 0)

        statement_timeout = connection.execute(
            "SHOW statement_timeout"
        ).fetchone()[0]

        print("Configured statement timeout:", statement_timeout)

        started = time.monotonic()

        try:
            connection.execute("SELECT pg_sleep(15)")

        except psycopg.errors.QueryCanceled:
            elapsed = time.monotonic() - started

            assert 9.5 <= elapsed < 14

            print("PASS: PostgreSQL statement timeout enforced")
            print(f"Timeout duration: {elapsed:.2f} seconds")

        else:
            raise AssertionError(
                "Expected PostgreSQL statement timeout"
            )

    finally:
        connection.rollback()

    assert connection.execute(
        "SELECT 1"
    ).fetchone()[0] == 1

    print("PASS: Connection usable after statement timeout")
    print("PASS: Statement timeout verification complete")