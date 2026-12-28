import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import main


def test_sqlite_concurrent_customer_authentication(monkeypatch):
    barrier = Barrier(2, timeout=10)

    class OverlappingCursor(sqlite3.Cursor):
        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)

            if "FROM customers" in sql and "api_key_hash" in sql:
                barrier.wait()

            return result

    class TestConnection(sqlite3.Connection):
        def cursor(self, *args, **kwargs):
            kwargs.setdefault("factory", OverlappingCursor)
            return super().cursor(*args, **kwargs)

    connection = sqlite3.connect(
        ":memory:",
        check_same_thread=False,
        factory=TestConnection,
    )

    try:
        connection.execute(
            """
            CREATE TABLE customers (
                customer_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                api_key_hash TEXT NOT NULL UNIQUE,
                monthly_limit INTEGER NOT NULL,
                active INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        monkeypatch.setattr(main, "DB_ENGINE", "sqlite")
        monkeypatch.setattr(main, "conn", connection)
        monkeypatch.setattr(main, "cursor", connection.cursor())
        monkeypatch.setattr(main, "ROUTER_API_KEY", None)

        monkeypatch.setattr(
            main,
            "enforce_customer_rate_limit",
            lambda customer_id: None,
        )

        first = main.create_customer("Concurrency A", 100)
        second = main.create_customer("Concurrency B", 200)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    main.verify_api_key,
                    [first["api_key"], second["api_key"]],
                )
            )

        assert results[0]["customer_id"] == first["customer_id"]
        assert results[1]["customer_id"] == second["customer_id"]

        assert results[0]["name"] == "Concurrency A"
        assert results[1]["name"] == "Concurrency B"

        assert results[0]["monthly_limit"] == 100
        assert results[1]["monthly_limit"] == 200

        assert results[0]["type"] == "customer"
        assert results[1]["type"] == "customer"

    finally:
        connection.close()
