import hashlib
import sqlite3
import unittest
from browser_sessions import issue_session, read_session, revoke_session
from sqlite_sessions import ensure_session_schema


class SessionTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('''CREATE TABLE customers (
            customer_id TEXT PRIMARY KEY, name TEXT, monthly_limit INTEGER,
            api_key_hash TEXT, active INTEGER)''')
        db.execute("INSERT INTO customers VALUES ('a','QA',5,'h',1)")
        ensure_session_schema(db)

    def test_round_trip(self):
        token = issue_session(self.db, 'a', 'h')
        row = self.db.execute('SELECT session_token_hash, expires_at-created_at FROM customer_sessions').fetchone()
        self.assertEqual(row, (hashlib.sha256(token.encode()).hexdigest(), 43200))
        self.assertEqual(read_session(self.db, token), dict(
            type='customer', customer_id='a', name='QA', monthly_limit=5))
        self.assertIsNone(read_session(self.db, None))
        self.assertIsNone(read_session(self.db, 'z' * 43))

    def test_logout(self):
        a = issue_session(self.db, 'a', 'h')
        b = issue_session(self.db, 'a', 'h')
        revoke_session(self.db, a)
        revoke_session(self.db, a)
        self.assertIsNone(read_session(self.db, a))
        self.assertIsNotNone(read_session(self.db, b))

    def test_expiry(self):
        token = issue_session(self.db, 'a', 'h')
        self.db.execute('UPDATE customer_sessions SET created_at=1, expires_at=2')
        self.assertIsNone(read_session(self.db, token))

    def test_key_change(self):
        token = issue_session(self.db, 'a', 'h')
        self.db.execute("UPDATE customers SET api_key_hash='new'")
        self.assertIsNone(read_session(self.db, token))
        self.assertIsNone(issue_session(self.db, 'a', 'h'))
        self.db.execute('UPDATE customers SET active=0')
        self.assertIsNone(issue_session(self.db, 'a', 'new'))
