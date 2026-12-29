"""Use a dedicated connection per request. The caller owns the transaction."""
import hashlib
import re
import secrets
import sqlite3

SESSION_SECONDS = 12 * 3600


def _digest(token):
    if isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        return hashlib.sha256(token.encode('ascii')).hexdigest()
    return None


def issue_session(db, customer_id, key_hash):
    token = secrets.token_urlsafe(32)
    sql = '''
        INSERT INTO customer_sessions
            (session_token_hash, customer_id, expires_at)
        SELECT %s, customer_id, {expiry}
        FROM customers
        WHERE customer_id = %s AND api_key_hash = %s AND active = 1
    '''
    if isinstance(db, sqlite3.Connection):
        expiry = "CAST(strftime('%s','now') AS INTEGER) + ?"
        stmt = sql.replace('%s', '?').format(expiry=expiry)
    else:
        expiry = "statement_timestamp() + %s * INTERVAL '1 second'"
        stmt = sql.format(expiry=expiry) + ' FOR SHARE'
    result = db.execute(stmt, (_digest(token), SESSION_SECONDS, customer_id, key_hash))
    return token if result.rowcount == 1 else None


def read_session(db, token):
    digest = _digest(token)
    if digest is None:
        return None
    now = 'statement_timestamp()'
    if isinstance(db, sqlite3.Connection):
        now = "CAST(strftime('%s','now') AS INTEGER)"
    param = '?' if isinstance(db, sqlite3.Connection) else '%s'
    row = db.execute(f'''
        SELECT c.customer_id, c.name, c.monthly_limit
        FROM customer_sessions s JOIN customers c ON c.customer_id = s.customer_id
        WHERE s.session_token_hash = {param} AND c.active = 1 AND s.expires_at > {now}
    ''', (digest,)).fetchone()
    if row is None:
        return None
    return dict(type='customer', customer_id=row[0], name=row[1], monthly_limit=row[2])


def revoke_session(db, token):
    digest = _digest(token)
    if digest is not None:
        param = '?' if isinstance(db, sqlite3.Connection) else '%s'
        db.execute(f'DELETE FROM customer_sessions WHERE session_token_hash = {param}', (digest,))
