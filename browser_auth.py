from contextlib import closing

from fastapi import HTTPException, Request, Response

from browser_sessions import SESSION_SECONDS, issue_session, read_session, revoke_session


def install_browser_auth(app, env, connect, verify, hash_key, limit):
    secure = env == 'production'
    cookie = '__Host-agent-router' if secure else 'agent-router-dev'
    origins = {'https://app.agentrouterhq.com'} if secure else {
        'http://localhost:5173', 'http://127.0.0.1:5173'
    }

    def guard(request):
        if request.headers.get('x-agent-router') != 'workspace':
            raise HTTPException(403, 'Workspace header required')
        origin = request.headers.get('origin')
        if request.method != 'GET' or origin is not None:
            if origin not in origins:
                raise HTTPException(403, 'Invalid origin')
        if secure and request.headers.get('host') != 'app.agentrouterhq.com':
            raise HTTPException(403, 'Invalid workspace host')

    @app.post('/auth/login')
    def login(request: Request, response: Response):
        guard(request)
        key = request.headers.get('x-api-key')
        if not key or not key.isascii():
            raise HTTPException(401, 'Customer API key required')
        auth = verify(key)
        if auth['type'] != 'customer':
            raise HTTPException(403, 'Customer access required')
        with closing(connect()) as db, db:
            token = issue_session(db, auth['customer_id'], hash_key(key))
            if token is None:
                raise HTTPException(401, 'Invalid customer credentials')
            revoke_session(db, request.cookies.get(cookie))
        response.headers['Cache-Control'] = 'no-store'
        response.set_cookie(cookie, token, max_age=SESSION_SECONDS,
                            path='/', secure=secure, httponly=True, samesite='strict')
        return {k: auth[k] for k in ('customer_id', 'name', 'monthly_limit')}

    def session_customer(request: Request):
        guard(request)
        if 'x-api-key' in request.headers:
            raise HTTPException(400, 'Unexpected credentials')
        token = request.cookies.get(cookie)
        if not token:
            raise HTTPException(401, 'Sign in required')
        with closing(connect()) as db, db:
            auth = read_session(db, token)
        if auth is None:
            raise HTTPException(401, 'Sign in required')
        limit(auth['customer_id'])
        return auth

    @app.get('/auth/session')
    def restore(request: Request, response: Response):
        auth = session_customer(request)
        response.headers['Cache-Control'] = 'no-store'
        return {k: auth[k] for k in ('customer_id', 'name', 'monthly_limit')}

    @app.post('/auth/logout')
    def logout(request: Request):
        guard(request)
        with closing(connect()) as db, db:
            revoke_session(db, request.cookies.get(cookie))
        response = Response(status_code=204, headers={'Cache-Control': 'no-store'})
        response.delete_cookie(cookie, path='/', secure=secure, httponly=True, samesite='strict')
        return response

    return session_customer
