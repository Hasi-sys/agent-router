"""SQLite schema for dashboard sessions. Call once during app startup."""

import sqlite3


def ensure_session_schema(conn: sqlite3.Connection) -> None:
    """Store SHA-256 digests and UTC Unix seconds, never plaintext tokens."""
    # Use individual statements so we never commit an outer transaction.
    # Existing SQLite connections may have foreign keys disabled. Explicit
    # triggers keep session ownership and revocation independent of that flag.
    statements = (
        """
        CREATE TABLE IF NOT EXISTS customer_sessions (
            session_token_hash TEXT PRIMARY KEY NOT NULL
                CHECK (length(session_token_hash) = 64
                       AND instr(session_token_hash, char(0)) = 0
                       AND session_token_hash NOT GLOB '*[^0-9a-f]*'),
            customer_id TEXT NOT NULL REFERENCES customers(customer_id)
                ON DELETE CASCADE,
            created_at INTEGER NOT NULL DEFAULT (CAST(strftime('%s','now') AS INTEGER))
                CHECK (typeof(created_at) = 'integer'),
            expires_at INTEGER NOT NULL
                CHECK (typeof(expires_at) = 'integer' AND expires_at > created_at)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_customer_sessions_customer_id
        ON customer_sessions(customer_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_customer_sessions_expires_at
        ON customer_sessions(expires_at)
        """,
        """
        CREATE TRIGGER IF NOT EXISTS customer_sessions_check_owner
        BEFORE INSERT ON customer_sessions
        WHEN NOT EXISTS (
            SELECT 1 FROM customers WHERE customer_id = NEW.customer_id AND active = 1
        )
        BEGIN
            SELECT RAISE(ABORT, 'Active session owner required');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS customer_sessions_keep_owner
        BEFORE UPDATE OF customer_id ON customer_sessions
        WHEN OLD.customer_id IS NOT NEW.customer_id
        BEGIN
            SELECT RAISE(ABORT, 'Session owner cannot change');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS customer_sessions_revoke_on_change
        AFTER UPDATE OF api_key_hash, active, customer_id ON customers
        WHEN OLD.api_key_hash IS NOT NEW.api_key_hash
          OR OLD.customer_id IS NOT NEW.customer_id
          OR NEW.active IS NOT 1
        BEGIN
            DELETE FROM customer_sessions WHERE customer_id = OLD.customer_id;
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS customer_sessions_revoke_on_delete
        AFTER DELETE ON customers
        BEGIN
            DELETE FROM customer_sessions WHERE customer_id = OLD.customer_id;
        END
        """,
    )
    conn.execute("SAVEPOINT create_customer_sessions")
    try:
        for statement in statements:
            conn.execute(statement)
    except sqlite3.Error:
        conn.execute("ROLLBACK TO create_customer_sessions")
        raise
    finally:
        conn.execute("RELEASE create_customer_sessions")
