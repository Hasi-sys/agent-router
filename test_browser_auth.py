import sqlite3

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from browser_auth import install_browser_auth
from sqlite_sessions import ensure_session_schema


def test_workspace(tmp_path):
    path = tmp_path / 'test.db'

    def connect():
        return sqlite3.connect(path)

    db = connect()
    db.execute('CREATE TABLE customers(customer_id TEXT PRIMARY KEY, name, monthly_limit, api_key_hash, active)')
    db.execute("INSERT INTO customers VALUES ('a','QA',5,'hash',1)")
    ensure_session_schema(db)
    db.commit()
    db.close()

    def verify(key):
        if key == 'system':
            return dict(type='system')
        if key != 'test':
            raise HTTPException(401)
        return dict(type='customer', customer_id='a', name='QA', monthly_limit=5)

    app = FastAPI()
    hits = []
    install_browser_auth(app, 'production', connect, verify, lambda key: 'hash', hits.append)
    origin = 'https://app.agentrouterhq.com'
    headers = {'Origin': origin, 'X-Agent-Router': 'workspace'}
    with TestClient(app, base_url=origin, headers=headers) as c:
        assert c.get('/auth/session').status_code == 401
        assert c.post('/auth/login', headers={'x-api-key': 'system'}).status_code == 403
        assert c.post('/auth/login', headers={'x-api-key': 'bad'}).status_code == 401
        res = c.post('/auth/login', headers={'x-api-key': 'test'})
        assert res.status_code == 200
        cookie = res.headers['set-cookie'].lower()
        assert all(x in cookie for x in ('httponly', 'secure', 'samesite=strict', 'max-age=43200'))
        assert res.json() == dict(customer_id='a', name='QA', monthly_limit=5)
        saved = c.cookies.get('__Host-agent-router')
        assert saved
        assert c.get('/auth/session').json() == res.json()
        assert hits == ['a']
        assert c.post('/auth/logout', headers={'Origin': 'https://example.org'}).status_code == 403
        assert c.post('/auth/logout').status_code == 204
        assert c.get('/auth/session').status_code == 401
        c.cookies.set('__Host-agent-router', saved)
        assert c.get('/auth/session').status_code == 401
