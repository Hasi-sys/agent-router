"""In-memory tests. No app imports, network calls, or live data."""

import sqlite3
import unittest

from sqlite_sessions import ensure_session_schema


class TestSQLiteSessions(unittest.TestCase):
    foreign_keys = 0

    def setUp(self):
        self.db = db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute(f"PRAGMA foreign_keys = {self.foreign_keys}")
        db.execute("""
            CREATE TABLE customers (
                customer_id TEXT PRIMARY KEY,
                api_key_hash TEXT NOT NULL UNIQUE,
                active INTEGER NOT NULL,
                monthly_limit INTEGER NOT NULL
            )
        """)
        db.executemany("INSERT INTO customers VALUES (?, ?, ?, 5)", [
            ("a", "key1", 1), ("b", "key2", 1), ("inactive", "key3", 0)
        ])
        db.commit()
        ensure_session_schema(db)

    def add(self, owner, digest, expiry=200):
        self.db.execute("INSERT INTO customer_sessions "
                        "(session_token_hash, customer_id, created_at, expires_at) "
                        "VALUES (?, ?, 100, ?)", (digest, owner, expiry))

    def owners(self):
        return self.db.execute("SELECT customer_id FROM customer_sessions "
                               "ORDER BY customer_id").fetchall()

    def check_revocation(self, change):
        self.add("a", "a" * 64)
        self.add("a", "b" * 64)
        self.add("b", "c" * 64)
        self.db.execute(change)
        self.db.execute("UPDATE customers SET active=1 WHERE customer_id='a'")
        self.assertEqual(self.owners(), [("b",)])

    def test_rotation(self):
        self.check_revocation("UPDATE customers SET api_key_hash='new' WHERE customer_id='a'")

    def test_deactivation(self):
        self.check_revocation("UPDATE customers SET active=0 WHERE customer_id='a'")

    def test_deletion(self):
        self.check_revocation("DELETE FROM customers WHERE customer_id='a'")

    def test_repeat_setup_preserves_sessions_and_transaction(self):
        self.add("a", "a" * 64)
        ensure_session_schema(self.db)
        self.db.execute("UPDATE customers SET monthly_limit=10, api_key_hash=api_key_hash")
        self.assertEqual(self.owners(), [("a",)])
        self.db.rollback()
        self.assertEqual(self.owners(), [])
        indexes = {r[1] for r in self.db.execute("PRAGMA index_list(customer_sessions)")}
        self.assertIn("idx_customer_sessions_customer_id", indexes)
        self.assertIn("idx_customer_sessions_expires_at", indexes)

    def test_invalid_sessions(self):
        for args in [
            ("missing", "a" * 64, 200), ("inactive", "a" * 64, 200),
            ("a", "a" * 63, 200), ("a", "G" * 64, 200), ("a", None, 200),
            ("a", "a" * 64, 100), ("a", "a" * 64, 99), ("a", "a" * 64, "bad"),
        ]:
            with self.subTest(args=args), self.assertRaises(sqlite3.IntegrityError):
                self.add(*args)

    def test_token_cannot_be_reused_or_transferred(self):
        self.add("a", "a" * 64)
        with self.assertRaises(sqlite3.IntegrityError):
            self.add("b", "a" * 64)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE customer_sessions SET customer_id='b'")
        self.assertEqual(self.owners(), [("a",)])


class TestSQLiteSessionsWithForeignKeys(TestSQLiteSessions):
    foreign_keys = 1
