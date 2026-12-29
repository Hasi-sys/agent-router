"""Focused startup checks using simulated PostgreSQL responses."""

import unittest
from unittest.mock import MagicMock, patch

import postgres_database as pg


class TestPostgresSessionStartup(unittest.TestCase):
    def test_trigger_enabled(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (True,)
        pg.validate_session_revocation_trigger(conn)

    def test_trigger_missing_or_disabled(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (False,)
        with self.assertRaisesRegex(RuntimeError, "revocation trigger"):
            pg.validate_session_revocation_trigger(conn)

    def test_missing_session_table(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (1,)
        with patch.object(pg, "get_postgres_connection", create=True) as connect, \
             patch.object(pg, "postgres_table_exists", create=True,
                          side_effect=lambda _, name: name != "customer_sessions"):
            connect.return_value.__enter__.return_value = conn
            with self.assertRaisesRegex(RuntimeError, "Missing PostgreSQL tables: customer_sessions"):
                pg.validate_postgres_startup()

    def test_no_session_delete_permission(self):
        conn = MagicMock()

        def answer(sql, args):
            cursor = MagicMock()
            cursor.fetchone.return_value = (args != ("public.customer_sessions", "DELETE"),)
            return cursor

        conn.execute.side_effect = answer
        with self.assertRaisesRegex(RuntimeError, r"customer_sessions\.DELETE"):
            pg.validate_postgres_permissions(conn)
