from contextvars import ContextVar
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi import FastAPI, Query, HTTPException, Header, Depends, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from pydantic import (
    BaseModel,
    Field,
    EmailStr,
    ConfigDict,
    field_validator,
)
from dotenv import load_dotenv
from fastapi import Response
import uuid
import sqlite3
import json
import os
import urllib.request
import urllib.parse
import urllib.error
import secrets
import hashlib
import logging
import asyncio
import time
import re
from typing import Literal
from threading import Lock
from contextlib import asynccontextmanager, closing
from database import get_sqlite_connection, ensure_request_columns
from browser_auth import install_browser_auth
from postgres_database import (
    create_postgres_customer,
    create_postgres_early_access_lead,
    get_postgres_early_access_leads,
    get_postgres_connection,
    get_postgres_customer_by_api_key_hash,
    get_postgres_customer_usage,
    consume_postgres_customer_usage,
    consume_postgres_rate_limit,
    cleanup_postgres_rate_limits,
    rotate_postgres_customer_api_key,
    insert_postgres_admin_audit_log,
    save_postgres_request,
    get_postgres_requests,
    get_postgres_request,
    check_postgres_health,
    get_postgres_stats,
    validate_postgres_startup,
)
from datetime import datetime, timezone

logger = logging.getLogger("agent_router")
logger.setLevel(logging.INFO)

if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
    )
    logger.addHandler(handler)

logger.propagate = False

load_dotenv(dotenv_path=".env", override=False)

APP_ENV = os.getenv(
    "AGENT_ROUTER_ENV", "development"
).strip().lower()

if APP_ENV not in ("development", "testing", "production"):
    raise ValueError(
        "AGENT_ROUTER_ENV must be "
        "'development', 'testing', or 'production'"
    )

DB_PATH = os.getenv("AGENT_ROUTER_DB", "requests.db")

DB_ENGINE = os.getenv("AGENT_ROUTER_DB_ENGINE", "sqlite").lower()

if DB_ENGINE not in ("sqlite", "postgres"):
    raise ValueError(
        "AGENT_ROUTER_DB_ENGINE must be 'sqlite' or 'postgres'"
    )

if APP_ENV == "production":
    if DB_ENGINE != "postgres":
        raise RuntimeError(
            "Production requires PostgreSQL"
        )

    if not os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError(
            "Production requires DATABASE_URL"
        )

HUNTER_API_KEY = os.getenv("HUNTER_API_KEY")
APOLLO_API_KEY = os.getenv("APOLLO_API_KEY")
PDL_API_KEY = os.getenv("PDL_API_KEY")
ROUTER_API_KEY = os.getenv("ROUTER_API_KEY")

if APP_ENV == "production":
    if not ROUTER_API_KEY or len(ROUTER_API_KEY.strip()) < 32:
        raise RuntimeError(
            "Production requires a ROUTER_API_KEY "
            "of at least 32 characters"
        )

RATE_LIMIT_PER_MINUTE = int(
    os.getenv("AGENT_ROUTER_RATE_LIMIT_PER_MINUTE", "60")
)

if RATE_LIMIT_PER_MINUTE <= 0:
    raise ValueError(
        "AGENT_ROUTER_RATE_LIMIT_PER_MINUTE must be positive"
    )

IP_RATE_LIMIT_PER_MINUTE = int(
    os.getenv("AGENT_ROUTER_IP_RATE_LIMIT_PER_MINUTE", "300")
)

if IP_RATE_LIMIT_PER_MINUTE <= 0:
    raise ValueError(
        "AGENT_ROUTER_IP_RATE_LIMIT_PER_MINUTE must be positive"
    )

IP_RATE_LIMIT_MAX_ENTRIES = 10000

ip_rate_limit_records = {}
ip_rate_limit_lock = Lock()

EARLY_ACCESS_RATE_LIMIT = 5
EARLY_ACCESS_WINDOW_SECONDS = 600
EARLY_ACCESS_MAX_ENTRIES = 10000

early_access_rate_records = {}
early_access_rate_lock = Lock()


def consume_early_access_rate_limit(client_ip: str):
    """Apply a separate bounded rate limit to early-access submissions."""

    with early_access_rate_lock:
        now = int(time.monotonic())

        window_start = (
            now // EARLY_ACCESS_WINDOW_SECONDS
        ) * EARLY_ACCESS_WINDOW_SECONDS

        retry_after = (
            EARLY_ACCESS_WINDOW_SECONDS
            - (now % EARLY_ACCESS_WINDOW_SECONDS)
        )

        if early_access_rate_records:
            first_record = next(
                iter(early_access_rate_records.values())
            )

            if first_record[0] != window_start:
                early_access_rate_records.clear()

        record = early_access_rate_records.get(client_ip)

        if record is None:
            if (
                len(early_access_rate_records)
                >= EARLY_ACCESS_MAX_ENTRIES
            ):
                return False, retry_after

            early_access_rate_records[client_ip] = (
                window_start,
                1,
            )

            return True, retry_after

        if record[1] >= EARLY_ACCESS_RATE_LIMIT:
            return False, retry_after

        early_access_rate_records[client_ip] = (
            window_start,
            record[1] + 1,
        )

        return True, retry_after



def consume_ip_rate_limit(client_ip: str):
    """Apply a bounded per-IP fixed-window rate limit."""
    with ip_rate_limit_lock:
        now = int(time.monotonic())
        window_start = (now // 60) * 60
        retry_after = 60 - (now % 60)

        if ip_rate_limit_records:
            first_record = next(
                iter(ip_rate_limit_records.values())
            )

            if first_record[0] != window_start:
                ip_rate_limit_records.clear()

        record = ip_rate_limit_records.get(client_ip)

        if record is None:
            if len(ip_rate_limit_records) >= IP_RATE_LIMIT_MAX_ENTRIES:
                return False, retry_after

            ip_rate_limit_records[client_ip] = (
                window_start, 1
            )
            return True, retry_after

        if record[1] >= IP_RATE_LIMIT_PER_MINUTE:
            return False, retry_after

        ip_rate_limit_records[client_ip] = (
            window_start, record[1] + 1
        )

        return True, retry_after

    """Apply a bounded per-IP fixed-window rate limit."""

    now = int(time.monotonic())
    window_start = (now // 60) * 60
    retry_after = 60 - (now % 60)

    with ip_rate_limit_lock:
        record = ip_rate_limit_records.get(client_ip)

        if record is None or record[0] != window_start:

            if len(ip_rate_limit_records) >= IP_RATE_LIMIT_MAX_ENTRIES:
                expired = [
                    ip
                    for ip, value in ip_rate_limit_records.items()
                    if value[0] != window_start
                ]

                for ip in expired:
                    del ip_rate_limit_records[ip]

            if (
                client_ip not in ip_rate_limit_records
                and len(ip_rate_limit_records) >= IP_RATE_LIMIT_MAX_ENTRIES
            ):
                return False, retry_after

            ip_rate_limit_records[client_ip] = (
                window_start, 1
            )

            return True, retry_after

        if record[1] >= IP_RATE_LIMIT_PER_MINUTE:
            return False, retry_after

        ip_rate_limit_records[client_ip] = (
            window_start, record[1] + 1
        )

        return True, retry_after

def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()

def create_customer(name: str, monthly_limit: int = 1000) -> dict:
    customer_id = str(uuid.uuid4())
    raw_api_key = secrets.token_urlsafe(32)
    api_key_hash = hash_api_key(raw_api_key)
    created_at = datetime.now(timezone.utc).isoformat()
    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            create_postgres_customer(
                pg_conn,
                customer_id=customer_id,
                name=name,
                api_key_hash=api_key_hash,
                created_at=created_at,
                monthly_limit=monthly_limit,
            )

        return {
            "customer_id": customer_id,
            "name": name,
            "api_key": raw_api_key,
            "monthly_limit": monthly_limit,
            "created_at": created_at,
        }

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO customers (
            customer_id,
            name,
            api_key_hash,
            monthly_limit,
            active,
            created_at
        )
        VALUES (?, ?, ?, ?, 1, ?)
        """,
        (
            customer_id,
            name,
            api_key_hash,
            monthly_limit,
            created_at,
        ),
    )
    conn.commit()

    return {
        "customer_id": customer_id,
        "name": name,
        "api_key": raw_api_key,
        "monthly_limit": monthly_limit,
        "created_at": created_at,
    }


def rotate_customer_api_key(
    customer_id: str, *, commit: bool = True
) -> dict:
    new_api_key = secrets.token_urlsafe(32)
    new_api_key_hash = hash_api_key(new_api_key)

    result = conn.execute(
        """
        UPDATE customers
        SET api_key_hash = ?
        WHERE customer_id = ? AND active = 1
        """,
        (new_api_key_hash, customer_id),
    )

    if result.rowcount != 1:
        raise ValueError("Active customer not found")

    if commit:
        conn.commit()

    return {
        "customer_id": customer_id,
        "api_key": new_api_key,
    }

def current_usage_period() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")

def get_customer_usage(customer_id: str) -> int:
    period = current_usage_period()

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            return get_postgres_customer_usage(
                pg_conn, customer_id, period
            )

    row = conn.execute(

        """
        SELECT request_count
        FROM customer_usage
        WHERE customer_id = ? AND period = ?
        """,
        (customer_id, period),
    ).fetchone()

    return row[0] if row else 0

def consume_customer_usage(customer_id: str, monthly_limit: int) -> int:
    if monthly_limit <= 0:
        raise HTTPException(
            status_code=429,
            detail="Monthly usage limit reached"
        )

    period = current_usage_period()

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            updated_count = consume_postgres_customer_usage(
                pg_conn,
                customer_id,
                period,
                monthly_limit,
            )

            if updated_count is None:
                raise HTTPException(
                    status_code=429,
                    detail="Monthly usage limit reached",
                )

            return updated_count

    conn.execute(
        """
        INSERT INTO customer_usage (
            customer_id,
            period,
            request_count
        )
        VALUES (?, ?, 0)
        ON CONFLICT(customer_id, period) DO NOTHING
        """,
        (customer_id, period),
    )

    result = conn.execute(
        """
        UPDATE customer_usage
        SET request_count = request_count + 1
        WHERE customer_id = ?
          AND period = ?
          AND request_count < ?
        """,
        (customer_id, period, monthly_limit),
    )

    if result.rowcount != 1:
        conn.rollback()
        raise HTTPException(
            status_code=429,
            detail="Monthly usage limit reached"
        )

    conn.commit()

    return get_customer_usage(customer_id)

def consume_sqlite_rate_limit(
    customer_id, window_start, request_limit
):
    """Atomically consume one SQLite rate-limit request."""
    if request_limit <= 0:
        return None

    with closing(get_sqlite_connection(DB_PATH)) as rate_conn, rate_conn:
        result = rate_conn.execute(
            """
            INSERT INTO customer_rate_limits (
                customer_id, window_start, request_count
            )
            VALUES (?, ?, 1)
            ON CONFLICT (customer_id, window_start)
            DO UPDATE SET
                request_count = customer_rate_limits.request_count + 1
            WHERE customer_rate_limits.request_count < ?
            RETURNING request_count
            """,
            (customer_id, window_start, request_limit),
        ).fetchone()

        return result[0] if result else None

def cleanup_sqlite_rate_limits(cutoff_timestamp):
    """Delete expired SQLite rate-limit windows."""
    with closing(get_sqlite_connection(DB_PATH)) as rate_conn, rate_conn:
        result = rate_conn.execute(
            """
            DELETE FROM customer_rate_limits
            WHERE window_start < ?
            """,
            (cutoff_timestamp,),
        )

        return result.rowcount

def cleanup_expired_rate_limits():
    """Remove rate-limit windows older than 24 hours."""
    now = int(datetime.now(timezone.utc).timestamp())
    cutoff_timestamp = ((now // 60) * 60) - 86400

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            return cleanup_postgres_rate_limits(
                pg_conn,
                cutoff_timestamp,
            )

    return cleanup_sqlite_rate_limits(cutoff_timestamp)

def enforce_customer_rate_limit(customer_id: str) -> int:
    """Enforce the configured per-customer request limit."""
    now = int(datetime.now(timezone.utc).timestamp())
    window_start = (now // 60) * 60
    retry_after = 60 - (now % 60)

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            count = consume_postgres_rate_limit(
                pg_conn,
                customer_id,
                window_start,
                RATE_LIMIT_PER_MINUTE,
            )
    else:
        count = consume_sqlite_rate_limit(
            customer_id,
            window_start,
            RATE_LIMIT_PER_MINUTE,
        )

    if count is None:
        raise HTTPException(
            status_code=429,
            detail="Request rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )

    return count

def verify_api_key(x_api_key: str = Header(None)):
    if not x_api_key:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key"
        )

    if ROUTER_API_KEY and secrets.compare_digest(x_api_key, ROUTER_API_KEY):
        return {
            "type": "system",
            "customer_id": None,
            "name": "system"
        }

    api_key_hash = hash_api_key(x_api_key)

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            customer = get_postgres_customer_by_api_key_hash(
                pg_conn, api_key_hash
            )
    else:

        cursor = conn.cursor()
        customer = cursor.execute(
            """
            SELECT customer_id, name, monthly_limit, active
            FROM customers
            WHERE api_key_hash = ?
            """,
            (api_key_hash,),
        ).fetchone()

    if not customer or customer[3] != 1:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key"
        )

    enforce_customer_rate_limit(customer[0])

    return {
        "type": "customer",
        "customer_id": customer[0],
        "name": customer[1],
        "monthly_limit": customer[2],
    }
conn = None
cursor = None

if DB_ENGINE == "sqlite":

    conn = get_sqlite_connection(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS customers (
        customer_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        api_key_hash TEXT NOT NULL UNIQUE,
        monthly_limit INTEGER NOT NULL DEFAULT 1000,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS admin_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        action TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS customer_usage (
        customer_id TEXT NOT NULL,
        period TEXT NOT NULL,
        request_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (customer_id, period),
        FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS customer_rate_limits (
        customer_id TEXT NOT NULL,
        window_start INTEGER NOT NULL,
        request_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (customer_id, window_start),
        CHECK (request_count >= 0)
    )
    """)

    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_customer_rate_limits_window
    ON customer_rate_limits (window_start)
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS requests (
        request_id TEXT PRIMARY KEY,
        domain TEXT,
        need TEXT,
        max_cost REAL,
        max_latency_ms INTEGER,
        status TEXT,
        reason TEXT,
        provider TEXT,
        original_provider TEXT,
        fallback_used INTEGER,
        fallback_reason TEXT,
        cost REAL,
        latency_ms INTEGER,
        actual_provider_latency_ms INTEGER CHECK (actual_provider_latency_ms >= 0),
        result TEXT,
        created_at TEXT
    )
    """)

    conn.commit()

    ensure_request_columns(conn)
    from sqlite_sessions import ensure_session_schema

    ensure_session_schema(conn)

    request_columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info(requests)"
        ).fetchall()
    }

    if "actual_provider_latency_ms" not in request_columns:
        conn.execute(
            "ALTER TABLE requests "
            "ADD COLUMN actual_provider_latency_ms INTEGER "
            "CHECK (actual_provider_latency_ms >= 0)"
        )
        conn.commit()

async def rate_limit_cleanup_loop():
    """Periodically remove expired rate-limit records."""
    while True:
        await asyncio.sleep(3600)

        cleanup_worker = asyncio.create_task(
            asyncio.to_thread(cleanup_expired_rate_limits)
        )

        try:
            deleted = await asyncio.shield(cleanup_worker)

            logger.info(
                "Rate limit cleanup removed %s records",
                deleted,
            )

        except asyncio.CancelledError:
            try:
                await cleanup_worker
            except Exception:
                logger.error(
                    "Rate limit cleanup failed during shutdown"
                )
            raise

        except Exception:
            logger.error("Rate limit cleanup failed")

@asynccontextmanager
async def lifespan(app: FastAPI):
    if DB_ENGINE == "postgres":
        try:
            validate_postgres_startup()
        except Exception:
            logger.error("PostgreSQL startup validation failed")
            raise RuntimeError(
                "PostgreSQL startup validation failed"
            ) from None

        logger.info("PostgreSQL startup validation passed")

    cleanup_task = asyncio.create_task(
        rate_limit_cleanup_loop()
    )

    try:
        yield
    finally:
        cleanup_task.cancel()

        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass

app = FastAPI(lifespan=lifespan)

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        "AGENT_ROUTER_ALLOWED_HOSTS",
        "localhost,127.0.0.1,testserver"
    ).split(",")
    if host.strip()
]

if APP_ENV == "production":
    if not os.getenv(
        "AGENT_ROUTER_ALLOWED_HOSTS", ""
    ).strip():
        raise RuntimeError(
            "Production requires explicit allowed hosts"
        )

    if not ALLOWED_HOSTS:
        raise RuntimeError(
            "Production allowed hosts cannot be empty"
        )

    for host in ALLOWED_HOSTS:
        if "*" in host or host.lower() in (
            "localhost",
            "127.0.0.1",
            "testserver",
            "::1",
        ):
            raise RuntimeError(
                "Production requires explicit "
                "non-development allowed hosts"
            )

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=ALLOWED_HOSTS,
    www_redirect=False,
)

EARLY_ACCESS_MAX_BODY_BYTES = 16 * 1024


class EarlyAccessBodyLimitMiddleware:
    """Limit request body size for early-access submissions."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") != "/early-access"
        ):
            await self.app(scope, receive, send)
            return

        async def reject_request():
            response = JSONResponse(
                status_code=413,
                content={
                    "detail": "Request body too large"
                },
                headers={
                    "Cache-Control": "no-store",
                },
            )

            await response(scope, receive, send)

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    content_length = int(value)
                except ValueError:
                    response = JSONResponse(
                        status_code=400,
                        content={
                            "detail": "Invalid Content-Length"
                        },
                    )

                    await response(scope, receive, send)
                    return

                if content_length > EARLY_ACCESS_MAX_BODY_BYTES:
                    await reject_request()
                    return

        body = bytearray()

        while True:
            message = await receive()

            if message["type"] == "http.disconnect":
                return

            chunk = message.get("body", b"")

            if (
                len(body) + len(chunk)
                > EARLY_ACCESS_MAX_BODY_BYTES
            ):
                await reject_request()
                return

            body.extend(chunk)

            if not message.get("more_body", False):
                break

        body_delivered = False

        async def replay_receive():
            nonlocal body_delivered

            if not body_delivered:
                body_delivered = True

                return {
                    "type": "http.request",
                    "body": bytes(body),
                    "more_body": False,
                }

            return await receive()

        await self.app(scope, replay_receive, send)


app.add_middleware(EarlyAccessBodyLimitMiddleware)


def apply_security_headers(
    request: Request,
    response: Response,
) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=()"
    )

    # Prevent caching of database health responses.
    if request.url.path.rstrip("/") == "/health":
        response.headers["Cache-Control"] = "no-store"

    # Gradual HSTS rollout for production HTTPS traffic.
    if APP_ENV == "production" and request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=300"
        )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    client_ip = (
        request.client.host
        if request.client
        else "unknown"
    )

    allowed, retry_after = consume_ip_rate_limit(
        client_ip
    )

    if not allowed:
        response = JSONResponse(
            status_code=429,
            content={
                "detail": "IP request rate limit exceeded"
            },
            headers={
                "Retry-After": str(retry_after)
            },
        )
    elif (
        request.method == "POST"
        and request.url.path.rstrip("/") == "/early-access"
    ):
        lead_allowed, lead_retry_after = (
            consume_early_access_rate_limit(client_ip)
        )

        if not lead_allowed:
            response = JSONResponse(
                status_code=429,
                content={
                    "detail": (
                        "Too many early access requests. "
                        "Please try again later."
                    )
                },
                headers={
                    "Retry-After": str(lead_retry_after),
                    "Cache-Control": "no-store",
                },
            )
        else:
            response = await call_next(request)

    else:
        response = await call_next(request)

    apply_security_headers(request, response)

    return response


@app.exception_handler(Exception)
async def handle_unexpected_error(
    request: Request,
    exc: Exception,
):
    logger.error("Unhandled internal server error")

    response = JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error"
        },
    )

    apply_security_headers(request, response)

    return response

class EarlyAccessRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    full_name: str = Field(
        min_length=2,
        max_length=100,
    )

    email: EmailStr = Field(
        max_length=254,
    )

    company_name: str = Field(
        min_length=1,
        max_length=150,
    )

    use_case: str = Field(
        min_length=10,
        max_length=2000,
    )

    website: str = Field(
        default="",
        max_length=500,
        exclude=True,
    )

    @field_validator("email", mode="before")
    @classmethod
    def validate_email_input(cls, value):
        if not isinstance(value, str):
            raise ValueError("Invalid email address")

        value = value.strip()

        if len(value) > 254:
            raise ValueError("Email address is too long")

        if "<" in value or ">" in value:
            raise ValueError("Enter an email address only")

        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

class EnrichmentRequest(BaseModel):
    domain: str = Field(..., examples=["stripe.com"])
    need: list[str] = Field(..., min_length=1, examples=[["verified_email"]])
    max_cost: float | None = Field(default=None, gt=0, examples=[100])
    max_latency_ms: int | None = Field(default=None, gt=0, examples=[5000])

def choose_provider(need: list[str]):
    if "verified_email" in need:
        return "hunter"
    elif "vp_sales" in need:
        return "hunter"
    elif "employee_count" in need:
        return "pdl"
    else:
        return "pdl"

def call_hunter(domain: str, timeout_seconds: float = 10.0):

    if not HUNTER_API_KEY:
        raise ValueError("HUNTER_API_KEY is not configured")

    params = urllib.parse.urlencode({
        "domain": domain,
        "api_key": HUNTER_API_KEY
    })

    url = f"https://api.hunter.io/v2/domain-search?{params}"

    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Hunter API returned HTTP {e.code}") from e

    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError("Hunter API connection failed or timed out") from e

    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RuntimeError("Hunter API returned an invalid response") from e

    hunter_data = data.get("data", {})
    emails = hunter_data.get("emails", [])

    verified_emails = []
    contacts = []

    for email in emails:
        if not isinstance(email, dict):
            continue

        verification = email.get("verification")

        is_verified = (
            isinstance(verification, dict)
            and verification.get("status") == "valid"
            and isinstance(email.get("value"), str)
            and bool(email["value"].strip())
        )

        contact = {
            "email": email.get("value") if is_verified else None,
            "type": email.get("type"),
            "confidence": email.get("confidence"),
            "first_name": email.get("first_name"),
            "last_name": email.get("last_name"),
            "position": email.get("position"),
            "seniority": email.get("seniority"),
            "department": email.get("department"),
            "linkedin": email.get("linkedin"),
            "verification": verification,
            "email_verified": is_verified
        }

        contacts.append(contact)

        if is_verified:
            verified_emails.append(contact)

    return {
        "domain": hunter_data.get("domain", domain),
        "organization": hunter_data.get("organization"),
        "verified_emails": verified_emails,
        "contacts": contacts
    }

def call_apollo(domain: str, timeout_seconds: float = 10.0):
    if not APOLLO_API_KEY:
        raise ValueError("APOLLO_API_KEY is not configured")

    params = urllib.parse.urlencode({
        "domain": domain,
    })

    url = f"https://api.apollo.io/api/v1/organizations/enrich?{params}"

    request_obj = urllib.request.Request(
        url,
        method="GET",
        headers={
            "accept": "application/json",
            "Content-Type": "application/json",
            "x-api-key": APOLLO_API_KEY,
        },
    )

    try:
        with urllib.request.urlopen(
            request_obj,
            timeout=timeout_seconds,
        ) as response:
            data = json.loads(
                response.read().decode("utf-8")
            )

    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"Apollo API returned HTTP {e.code}"
        ) from e

    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(
            "Apollo API connection failed or timed out"
        ) from e

    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RuntimeError(
            "Apollo API returned an invalid response"
        ) from e

    organization = data.get("organization")

    if not organization:
        return {
            "organization": None,
        }

    return {
        "organization": {
            "name": organization.get("name"),
            "domain": organization.get("primary_domain"),
            "website": organization.get("website_url"),
            "industry": organization.get("industry"),
            "employee_count": organization.get(
                "estimated_num_employees"
            ),
            "annual_revenue": organization.get(
                "annual_revenue"
            ),
            "annual_revenue_printed": organization.get(
                "annual_revenue_printed"
            ),
            "city": organization.get("city"),
            "state": organization.get("state"),
            "country": organization.get("country"),
            "linkedin_url": organization.get(
                "linkedin_url"
            ),
        }
    }

def call_pdl(domain: str, timeout_seconds: float = 10.0):
    if not PDL_API_KEY:
        raise ValueError("PDL_API_KEY is not configured")

    params = urllib.parse.urlencode({
        "website": domain
    })

    url = f"https://api.peopledatalabs.com/v5/company/enrich?{params}"

    request_obj = urllib.request.Request(
        url,
        headers={
            "X-Api-Key": PDL_API_KEY,
            "accept": "application/json",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(request_obj, timeout=timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"PDL API returned HTTP {e.code}"
        ) from e

    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(
            "PDL API connection failed or timed out"
        ) from e

    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RuntimeError(
            "PDL API returned an invalid response"
        ) from e

    return {
        "employee_count": data.get("employee_count")
    }

provider_timeout_context = ContextVar(
    "provider_timeout_context",
    default=None
)


def execute_live_provider(provider: str, domain: str):
    provider_function = {
        "hunter": call_hunter,
        "apollo": call_apollo,
        "pdl": call_pdl,
    }.get(provider)

    if provider_function is None:
        raise ValueError(f"Unknown provider: {provider}")

    timeout_seconds = provider_timeout_context.get()

    if timeout_seconds is None:
        return provider_function(domain)

    return provider_function(
        domain,
        timeout_seconds=timeout_seconds
    )


def execute_provider_with_budget(
    provider: str,
    domain: str,
    log_entry: dict,
    max_latency_ms: int | None,
):
    attempted_providers = log_entry.setdefault(
        "_attempted_providers", []
    )

    timeout_seconds = None

    if max_latency_ms is not None:
        elapsed_ms = get_actual_provider_latency_ms(log_entry)
        remaining_ms = max_latency_ms - elapsed_ms

        if remaining_ms <= 0:
            raise TimeoutError(
                "Provider latency budget exhausted"
            )

        timeout_seconds = min(10.0, remaining_ms / 1000)

    token = provider_timeout_context.set(timeout_seconds)

    try:
        attempted_providers.append(provider)

        result = execute_live_provider(provider, domain)

        if (
            max_latency_ms is not None
            and get_actual_provider_latency_ms(log_entry)
            > max_latency_ms
        ):
            raise TimeoutError(
                "Provider exceeded latency budget"
            )

        return result

    finally:
        provider_timeout_context.reset(token)

def get_actual_provider_latency_ms(log_entry: dict) -> int:
    """Measure elapsed provider execution time in milliseconds."""
    started_ns = log_entry.get("_provider_started_ns")

    if started_ns is None:
        return 0

    elapsed_ns = time.perf_counter_ns() - started_ns

    return (max(0, elapsed_ns) + 999999) // 1000000


def provider_unavailable_response(
    log_entry: dict,
    provider: str,
    original_provider: str,
    fallback_reason,
    attempted_cost: float = 0.0,
):
    if "_attempted_providers" in log_entry:

        if log_entry["_attempted_providers"]:
            provider = log_entry["_attempted_providers"][-1]
        attempted_cost = calculate_attempt_cost(
            log_entry["_attempted_providers"]
        )

    log_entry.update({
        "status": "error",
        "reason": "provider_unavailable",
        "provider": provider,
        "original_provider": original_provider,
        "fallback_used": provider != original_provider,
        "fallback_reason": fallback_reason,
        "cost": attempted_cost,
        "latency_ms": None,
        "actual_provider_latency_ms": get_actual_provider_latency_ms(log_entry),
        "result": None,
    })

    logger.warning(
        "provider_unavailable provider=%s original_provider=%s fallback_used=%s",
        provider,
        original_provider,
        provider != original_provider,
    )

    save_request_to_db(log_entry)

    return JSONResponse(
        status_code=502,
        content={
            "status": "error",
            "provider": provider,
            "reason": "provider_unavailable",
            "cost": attempted_cost,
            "actual_provider_latency_ms": log_entry["actual_provider_latency_ms"],
        },
    )




def is_vp_sales_title(position) -> bool:
    """Identify VP-level sales job titles."""

    if not isinstance(position, str):
        return False

    title = position.casefold().replace(".", "")
    title = re.sub(r"[\W_]+", " ", title).strip()

    excluded = (
        r"\b(former|retired|assistant|associate|"
        r"deputy|secretary|intern|aspiring)\b"
    )

    if re.search(excluded, title):
        return False

    vp_pattern = r"\b(vp|svp|evp|vice president)\b"

    return bool(
        re.search(vp_pattern, title)
        and re.search(r"\bsales\b", title)
    )

def is_valid_employee_count(value) -> bool:
    """Validate a provider-reported employee count."""
    return (
        type(value) is int
        and value >= 0
    )

def get_mock_result(provider: str, need: list[str]):
    if provider == "hunter":
        return {
            "verified_email": "mock@stripe.com",
            "mock": True
        }

    if provider == "apollo":
        if "verified_email" in need:
            return {"verified_email": "mock@apollo.com", "mock": True}

        return {"vp_sales": "Mock VP of Sales", "mock": True}

    return {
    "employee_count": 8000,
    "mock": True,
    "message": "PDL integration not configured"
}

PROVIDER_CONFIG = {
    "hunter": {
        "cost": 0.05,
        "latency_ms": 1200,
        "capabilities": ["verified_email", "vp_sales"],
    },
    "apollo": {
        "cost": 0.03,
        "latency_ms": 800,
        "capabilities": ["employee_count"],
    },
    "pdl": {
        "cost": 0.08,
        "latency_ms": 1800,
        "capabilities": ["employee_count"],
    },
}

def get_mock_cost(provider: str):
    return PROVIDER_CONFIG.get(provider, {}).get("cost", 0.0)

def calculate_attempt_cost(attempted_providers: list[str]) -> float:
    """Calculate cumulative estimated provider attempt costs."""
    from decimal import Decimal

    total = sum(
        (
            Decimal(str(PROVIDER_CONFIG[provider]["cost"]))
            for provider in attempted_providers
        ),
        Decimal("0")
    )

    return float(total)


def can_attempt_provider(
    provider: str,
    attempted_providers: list[str],
    max_cost: float | None,
) -> bool:
    """Check whether another attempt fits the estimated budget."""
    if provider not in PROVIDER_CONFIG:
        return False

    if max_cost is None:
        return True

    projected_cost = calculate_attempt_cost(
        attempted_providers + [provider]
    )

    return projected_cost <= max_cost

def get_mock_latency(provider: str):
    return PROVIDER_CONFIG.get(provider, {}).get("latency_ms", 1800)

def calculate_attempt_latency(
    attempted_providers: list[str],
) -> int:
    """Calculate cumulative estimated provider latency."""
    return sum(
        PROVIDER_CONFIG[provider]["latency_ms"]
        for provider in attempted_providers
    )


def can_attempt_provider_latency(
    provider: str,
    attempted_providers: list[str],
    max_latency_ms: int | None,
) -> bool:
    """Check whether another attempt fits the estimated latency budget."""
    if provider not in PROVIDER_CONFIG:
        return False

    if max_latency_ms is None:
        return True

    projected_latency = calculate_attempt_latency(
        attempted_providers + [provider]
    )

    return projected_latency <= max_latency_ms

def provider_supports(provider: str, need: list[str]):
    capabilities = PROVIDER_CONFIG.get(provider, {}).get("capabilities", [])
    return all(item in capabilities for item in need)

def get_fallback_provider(provider: str):
    if provider == "pdl":
        return "apollo"

    if provider == "apollo":
        return "pdl"

    return "pdl"

def is_live_provider(provider: str) -> bool:
    if provider == "hunter":
        return bool(HUNTER_API_KEY)

    if provider == "apollo":
        return bool(APOLLO_API_KEY)

    if provider == "pdl":
        return bool(PDL_API_KEY)

    return False

def get_live_fallback_provider(provider: str, need: list[str]):
    fallback = get_fallback_provider(provider)

    if (
        fallback != provider
        and is_live_provider(fallback)
        and provider_supports(fallback, need)
    ):
        return fallback

    return None


def save_request_to_db(entry: dict):

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            save_postgres_request(pg_conn, entry)
        return

    existing = conn.execute(
        "SELECT customer_id FROM requests WHERE request_id = ?",
        (entry.get("request_id"),),
    ).fetchone()

    if existing is not None:
        if existing[0] != entry.get("customer_id"):
            raise ValueError(
                "Cannot change request customer ownership"
            )

    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO requests (
            request_id,
            customer_id,
            domain,
            need,
            max_cost,
            max_latency_ms,
            status,
            reason,
            provider,
            original_provider,
            fallback_used,
            fallback_reason,
            cost,
            latency_ms,
            actual_provider_latency_ms,
            result,
            created_at
        )

        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

        ON CONFLICT(request_id) DO UPDATE SET
            domain = excluded.domain,
            need = excluded.need,
            max_cost = excluded.max_cost,
            max_latency_ms = excluded.max_latency_ms,
            status = excluded.status,
            reason = excluded.reason,
            provider = excluded.provider,
            original_provider = excluded.original_provider,
            fallback_used = excluded.fallback_used,
            fallback_reason = excluded.fallback_reason,
            cost = excluded.cost,
            latency_ms = excluded.latency_ms,
            actual_provider_latency_ms = excluded.actual_provider_latency_ms,
            result = excluded.result
        WHERE requests.customer_id IS excluded.customer_id

        """,
        (
            entry.get("request_id"),
            entry.get("customer_id"),
            entry.get("domain"),
            json.dumps(entry.get("need")),
            entry.get("max_cost"),
            entry.get("max_latency_ms"),
            entry.get("status"),
            entry.get("reason"),
            entry.get("provider"),
            entry.get("original_provider"),
            1 if entry.get("fallback_used") else 0,
            entry.get("fallback_reason"),
            entry.get("cost"),
            entry.get("latency_ms"),
            entry.get("actual_provider_latency_ms"),
            json.dumps(entry.get("result")),
            entry.get("created_at")
        )
    )

    conn.commit()

@app.post("/admin/customers/{customer_id}/rotate-key")
def admin_rotate_customer_key(
    customer_id: str,
    response: Response,
    auth: dict = Depends(verify_api_key),
):
    if auth["type"] != "system":
        raise HTTPException(
            status_code=403,
            detail="System administrator access required",
        )

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"

    if DB_ENGINE == "postgres":
        new_api_key = secrets.token_urlsafe(32)
        new_api_key_hash = hash_api_key(new_api_key)

        try:
            with get_postgres_connection() as pg_conn:
                rotate_postgres_customer_api_key(
                    pg_conn,
                    customer_id,
                    new_api_key_hash,
                )

                insert_postgres_admin_audit_log(
                    pg_conn,
                    action="customer_api_key_rotated",
                    customer_id=customer_id,
                    actor="system",
                )

        except ValueError:
            raise HTTPException(
                status_code=404,
                detail="Active customer not found",
            )

        return {
            "customer_id": customer_id,
            "api_key": new_api_key,
        }

    try:

        result = rotate_customer_api_key(customer_id, commit=False)

        conn.execute(
            """
            INSERT INTO admin_audit_logs
                (action, customer_id, actor)
            VALUES (?, ?, ?)
            """,
            ("customer_api_key_rotated", customer_id, "system"),
        )
        conn.commit()

        return result

    except ValueError:
        raise HTTPException(
            status_code=404,
            detail="Active customer not found",
        )

    except Exception:
        conn.rollback()
        raise


def dashboard_auth(
    request: Request,
    response: Response,
    x_api_key: str = Header(None),
):
    """Authenticate dashboard sessions or existing API key clients."""
    if x_api_key is not None or 'x-agent-router' not in request.headers:
        return verify_api_key(x_api_key)

    auth = verify_browser_session(request)

    if request.headers.get('x-workspace-customer') != auth['customer_id']:
        raise HTTPException(
            status_code=409,
            detail='Workspace changed. Reload to continue.',
        )

    response.headers['Cache-Control'] = 'no-store'

    return auth


@app.post("/enrich")
def enrich(request: EnrichmentRequest, auth: dict = Depends(dashboard_auth)):

    request_id = str(uuid.uuid4())

    log_entry = {
    "request_id": request_id,
    "customer_id": auth.get("customer_id") if auth.get("type") == "customer" else None,
    "domain": request.domain,
    "need": request.need,
    "max_cost": request.max_cost,
    "max_latency_ms": request.max_latency_ms,
    "created_at": datetime.now(timezone.utc).isoformat()
}

    if not request.need:
        log_entry.update({
            "status": "rejected",
            "reason": "empty_need"
        })

        save_request_to_db(log_entry)

        return JSONResponse(
            status_code=400,
            content={
                "request_id": request_id,
                "status": "rejected",
                "reason": "empty_need"
            }
        )
    if not request.domain.strip():
        log_entry.update({
            "status": "rejected",
            "reason": "empty_domain"
        })

        save_request_to_db(log_entry)

        return JSONResponse(
            status_code=400,
            content={
                "request_id": request_id,
                "status": "rejected",
                "reason": "empty_domain"
            }
        )

    if auth["type"] == "customer":
        consume_customer_usage(
            auth["customer_id"],
            auth["monthly_limit"],
        )

    provider = choose_provider(request.need)

    if not provider_supports(provider, request.need):

        log_entry.update({
            "status": "rejected",
            "reason": "unsupported_need"
        })

        save_request_to_db(log_entry)

        return JSONResponse(
            status_code=400,
            content={
                "request_id": request_id,
                "status": "rejected",
                "reason": "unsupported_need",
                "need": request.need
            }
        )
    original_provider = provider
    fallback_reason = None
    fallback_provider = get_fallback_provider(provider)
    fallback_cost = get_mock_cost(fallback_provider)
    fallback_latency_ms = get_mock_latency(fallback_provider)

    cost = get_mock_cost(provider)
    latency_ms = get_mock_latency(provider)

    if request.max_cost is not None and cost > request.max_cost:
        if (
    fallback_cost <= request.max_cost
    and provider_supports(fallback_provider, request.need)
    and (
        request.max_latency_ms is None
        or fallback_latency_ms <= request.max_latency_ms
    )
):
            provider = fallback_provider
            fallback_reason = "cost"
            cost = fallback_cost
            latency_ms = fallback_latency_ms

        else:
            log_entry.update({
                "status": "rejected",
                "reason": "no_valid_provider",
                "provider": provider,
                "original_provider": original_provider,
                "fallback_used": False,
                "fallback_reason": None,
                "cost": cost,
                "latency_ms": latency_ms,
            })

            save_request_to_db(log_entry)

            return JSONResponse(
                status_code=400,
                content={
                    "request_id": request_id,
                    "status": "rejected",
                    "reason": "no_valid_provider",
                    "provider": provider,
                    "cost": cost,
                    "max_cost": request.max_cost
                }
            )

    # ... cost/fallback logic above ...

    if request.max_latency_ms is not None and latency_ms > request.max_latency_ms:
        if (
            fallback_latency_ms <= request.max_latency_ms
            and provider_supports(fallback_provider, request.need)
            and (
                request.max_cost is None
                or fallback_cost <= request.max_cost
            )
        ):
            provider = fallback_provider
            fallback_reason = "latency"
            cost = fallback_cost
            latency_ms = fallback_latency_ms
        else:
            log_entry.update({
                "status": "rejected",
                "reason": "no_valid_provider"
            })

            save_request_to_db(log_entry)

            return JSONResponse(
                status_code=400,
                content={
                    "request_id": request_id,
                    "status": "rejected",
                    "reason": "no_valid_provider",
                    "provider": provider,
                    "latency_ms": latency_ms,
                    "max_latency_ms": request.max_latency_ms
                }
            )

    # IMPORTANT: this is OUTSIDE the max_latency block

    if not is_live_provider(provider):
        live_fallback = get_live_fallback_provider(
            provider,
            request.need,
        )

        if live_fallback is None:
            return provider_unavailable_response(
                log_entry,
                provider,
                original_provider,
                fallback_reason,
                attempted_cost=0.0,
            )

        if not can_attempt_provider(
            live_fallback,
            [],
            request.max_cost,
        ):
            return provider_unavailable_response(
                log_entry,
                provider,
                original_provider,
                fallback_reason,
            )

        if (
            request.max_latency_ms is not None
            and get_mock_latency(live_fallback)
            > request.max_latency_ms
        ):
            return provider_unavailable_response(
                log_entry,
                provider,
                original_provider,
                fallback_reason,
            )

        provider = live_fallback
        fallback_reason = "provider_unavailable"
        cost = get_mock_cost(provider)
        latency_ms = get_mock_latency(provider)

    log_entry["_provider_started_ns"] = time.perf_counter_ns()

    if provider == "hunter":
        try:
            result = execute_provider_with_budget(provider, request.domain, log_entry, request.max_latency_ms)

        except Exception:
            live_fallback = get_live_fallback_provider(
                provider,
                request.need
            )

            if live_fallback is None:
                return provider_unavailable_response(
                    log_entry,
                    provider,
                    original_provider,
                    fallback_reason,
                    attempted_cost=calculate_attempt_cost(
                        ["hunter"]
                    ),
                )

            provider = live_fallback
            fallback_reason = "provider_unavailable"

            if provider == "apollo":
                try:
                    result = execute_provider_with_budget(provider, request.domain, log_entry, request.max_latency_ms)
                except Exception:
                    if get_live_fallback_provider(provider, request.need) == "pdl":
                        provider = "pdl"
                        fallback_reason = "provider_unavailable"
                        try:
                            result = execute_provider_with_budget(provider, request.domain, log_entry, request.max_latency_ms)
                        except Exception:
                            return JSONResponse(
                                status_code=502,
                                content={
                                    "status": "error",
                                    "provider": "apollo",
                                    "reason": "provider_unavailable",
                                },
                            )
                    else:
                        return JSONResponse(
                            status_code=502,
                            content={
                                "status": "error",
                                "provider": "apollo",
                                "reason": "provider_unavailable",
                            },
                        )

        if provider == "hunter":
            contacts = result.pop(
                "contacts",
                result.get("verified_emails", [])
            )

            if "vp_sales" in request.need:
                sales_people = []

                for person in contacts:
                    if not isinstance(person, dict):
                        continue

                    if is_vp_sales_title(person.get("position")):
                        sales_people.append(person)

                result["vp_sales"] = sales_people

            if "verified_email" not in request.need:
                result.pop("verified_emails", None)

    elif provider in ("apollo", "pdl"):
        attempted_providers = [provider]
        cost = calculate_attempt_cost(attempted_providers)

        try:
            result = execute_provider_with_budget(provider, request.domain, log_entry, request.max_latency_ms)

            if provider == "apollo":
                organization = (
                    result.get("organization")
                    if isinstance(result, dict)
                    else None
                )

                if (
                    not isinstance(organization, dict)
                    or not is_valid_employee_count(organization.get("employee_count"))
                ):
                    raise ValueError("Invalid Apollo response")

            if provider == "pdl":
                if (
                    not isinstance(result, dict)
                    or not is_valid_employee_count(result.get("employee_count"))
                ):
                    raise ValueError("Invalid PDL response")

        except Exception:
            failed_provider = provider
            live_fallback = get_live_fallback_provider(
                failed_provider,
                request.need,
            )

            if live_fallback is None:
                return provider_unavailable_response(
                    log_entry,
                    failed_provider,
                    original_provider,
                    "provider_unavailable",
                    attempted_cost=cost,
                )

            if not can_attempt_provider(
                live_fallback,
                attempted_providers,
                request.max_cost,
            ):
                return provider_unavailable_response(
                    log_entry,
                    failed_provider,
                    original_provider,
                    "provider_unavailable",
                    attempted_cost=cost,
                )

            if not can_attempt_provider_latency(
                live_fallback,
                attempted_providers,
                request.max_latency_ms,
            ):
                return provider_unavailable_response(
                    log_entry,
                    failed_provider,
                    original_provider,
                    "provider_unavailable",
                    attempted_cost=cost,
                )

            attempted_providers.append(live_fallback)
            cost = calculate_attempt_cost(attempted_providers)
            latency_ms = calculate_attempt_latency(
                attempted_providers
            )

            try:
                fallback_result = execute_provider_with_budget(live_fallback, request.domain, log_entry, request.max_latency_ms)

                if live_fallback == "pdl":
                    if (
                        not isinstance(fallback_result, dict)
                        or not is_valid_employee_count(
                            fallback_result.get("employee_count")
                        )
                    ):
                        raise ValueError("Invalid PDL fallback response")

                if live_fallback == "apollo":
                    organization = (
                        fallback_result.get("organization")
                        if isinstance(fallback_result, dict)
                        else None
                    )

                    if (
                        not isinstance(organization, dict)
                        or not is_valid_employee_count(
                            organization.get("employee_count")
                        )
                    ):
                        raise ValueError("Invalid Apollo fallback response")

                result = fallback_result

            except Exception:
                return provider_unavailable_response(
                    log_entry,
                    live_fallback,
                    original_provider,
                    "provider_unavailable",
                    attempted_cost=cost,
                )

            provider = live_fallback
            fallback_reason = "provider_unavailable"

    else:
        if APP_ENV == "production":
            return provider_unavailable_response(
                log_entry,
                provider,
                original_provider,
                fallback_reason,
            )

        result = get_mock_result(provider, request.need)

    if APP_ENV == "production" and result.get("mock") is True:
        return provider_unavailable_response(
            log_entry,
            provider,
            original_provider,
            fallback_reason,
            attempted_cost=cost,
        )

    actual_provider_latency_ms = get_actual_provider_latency_ms(
        log_entry
    )

    response_status = "mock" if result.get("mock") is True else "success"

    log_entry.update({
        "status": response_status,
        "provider": provider,
        "original_provider": original_provider,
        "fallback_used": provider != original_provider,
        "fallback_reason": fallback_reason,
        "cost": cost,
        "latency_ms": latency_ms,
        "actual_provider_latency_ms": actual_provider_latency_ms,
        "result": result
    })

    save_request_to_db(log_entry)

    return {
            "request_id": request_id,
            "domain": request.domain,
            "need": request.need,
            "max_cost": request.max_cost,
            "max_latency_ms": request.max_latency_ms,
            "provider": provider,
            "original_provider": original_provider,
            "fallback_used": provider != original_provider,
            "fallback_reason": fallback_reason,
            "result": result,
            "cost": cost,
            "latency_ms": latency_ms,
            "actual_provider_latency_ms": actual_provider_latency_ms,
            "status": response_status
    }
@app.get(
    "/requests",
    responses={
        401: {"description": "Invalid or missing API key"}
    }
)
def get_requests(
    limit: int = Query(10, ge=1, le=100),
    auth: dict = Depends(dashboard_auth),
):

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            rows = get_postgres_requests(
                pg_conn,
                auth["type"],
                auth.get("customer_id"),
                limit,
            )
    else:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT
                request_id,
                domain,
                need,
                max_cost,
                max_latency_ms,
                status,
                reason,
                provider,
                original_provider,
                fallback_used,
                fallback_reason,
                cost,
                latency_ms,
                result,
                created_at,
                actual_provider_latency_ms
            FROM requests
            WHERE (? = 'system' OR customer_id = ?)
            ORDER BY created_at DESC
            LIMIT ?
        """, (
            auth["type"],
            auth.get("customer_id"),
            limit,
        ))

        rows = cursor.fetchall()

    return [
        {
            "request_id": row[0],
            "domain": row[1],
            "need": json.loads(row[2]) if row[2] else None,
            "max_cost": row[3],
            "max_latency_ms": row[4],
            "status": row[5],
            "reason": row[6],
            "provider": row[7],
            "original_provider": row[8],
            "fallback_used": bool(row[9]) if row[9] is not None else None,
            "fallback_reason": row[10],
            "cost": row[11],
            "latency_ms": row[12],
            "result": json.loads(row[13]) if row[13] else None,
            "created_at": row[14],
        "actual_provider_latency_ms": row[15]
        }
        for row in rows
    ]

@app.get("/requests/{request_id}")
def get_request(
    request_id: str,
    auth: dict = Depends(dashboard_auth),
):

    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            row = get_postgres_request(
                pg_conn,
                request_id,
                auth["type"],
                auth.get("customer_id"),
            )
    else:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT
                request_id,
                domain,
                need,
                max_cost,
                max_latency_ms,
                status,
                reason,
                provider,
                original_provider,
                fallback_used,
                fallback_reason,
                cost,
                latency_ms,
                result,
                created_at,
                actual_provider_latency_ms
            FROM requests
            WHERE request_id = ?
            AND (? = 'system' OR customer_id = ?)
        """, (
            request_id,
            auth["type"],
            auth.get("customer_id"),
        ))

        row = cursor.fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Request not found"
        )

    return {
        "request_id": row[0],
        "domain": row[1],
        "need": json.loads(row[2]) if row[2] else None,
        "max_cost": row[3],
        "max_latency_ms": row[4],
        "status": row[5],
        "reason": row[6],
        "provider": row[7],
        "original_provider": row[8],
        "fallback_used": bool(row[9]) if row[9] is not None else None,
        "fallback_reason": row[10],
        "cost": row[11],
        "latency_ms": row[12],
        "result": json.loads(row[13]) if row[13] else None,
        "created_at": row[14],
        "actual_provider_latency_ms": row[15]
    }

@app.get("/admin/early-access")
def admin_get_early_access_leads(
    response: Response,
    auth: dict = Depends(verify_api_key),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: Literal[
        "new",
        "contacted",
        "qualified",
        "converted",
        "rejected",
    ] | None = Query(default=None),
):
    import psycopg

    if auth["type"] != "system":
        raise HTTPException(
            status_code=403,
            detail="System administrator access required",
        )

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"

    if DB_ENGINE != "postgres":
        raise HTTPException(
            status_code=503,
            detail="Lead retrieval is temporarily unavailable",
        )

    try:
        with get_postgres_connection() as pg_conn:
            rows = get_postgres_early_access_leads(
                pg_conn,
                auth_type=auth["type"],
                limit=limit,
                offset=offset,
                status=status,
            )

    except psycopg.Error:
        logger.error("Early access lead retrieval failed")

        raise HTTPException(
            status_code=503,
            detail="Lead retrieval is temporarily unavailable",
        ) from None

    leads = [
        {
            "lead_id": str(row[0]),
            "full_name": row[1],
            "email": row[2],
            "company_name": row[3],
            "use_case": row[4],
            "status": row[5],
            "created_at": row[6].isoformat(),
        }
        for row in rows
    ]

    return {
        "status": "ok",
        "count": len(leads),
        "limit": limit,
        "offset": offset,
        "leads": leads,
    }


@app.post("/early-access")
def submit_early_access_request(
    request: EarlyAccessRequest,
    response: Response,
):
    import psycopg

    confirmation = {
        "status": "ok",
        "message": (
            "Thank you for your interest in Agent Router. "
            "Your early access request has been received."
        ),
    }

    response.headers["Cache-Control"] = "no-store"

    # Silently discard suspected automated submissions.
    if request.website.strip():
        return confirmation

    if DB_ENGINE != "postgres":
        raise HTTPException(
            status_code=503,
            detail="Early access is temporarily unavailable",
        )

    try:
        with get_postgres_connection() as pg_conn:
            create_postgres_early_access_lead(
                pg_conn,
                lead_id=uuid.uuid4(),
                full_name=request.full_name,
                email=request.email,
                company_name=request.company_name,
                use_case=request.use_case,
            )

    except psycopg.Error:
        logger.error("Early access database operation failed")

        raise HTTPException(
            status_code=503,
            detail="Early access is temporarily unavailable",
        ) from None

    return confirmation

@app.get("/health")
def health():
    try:
        if DB_ENGINE == "postgres":
            connected = check_postgres_health()
        else:
            row = conn.execute("SELECT 1").fetchone()
            connected = row is not None and row[0] == 1

        if not connected:
            raise RuntimeError("Database health check failed")

    except Exception:
        logger.error("Database health check failed")

        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )

    return {
        "status": "ok",
        "database": "connected",
        "database_engine": DB_ENGINE,
    }

def root():
    return {
        "name": "Agent Router API",
        "status": "running",
        "docs": "/docs",
        "health": "/health",
        "requests": "/requests"
    }

@app.get("/version")
def version():
    return {
        "version": "0.1.0",
        "stage": "MVP"
    }


def get_browser_session_connection():
    if DB_ENGINE == 'postgres':
        return get_postgres_connection()

    return get_sqlite_connection(DB_PATH)


verify_browser_session = install_browser_auth(
    app,
    APP_ENV,
    get_browser_session_connection,
    verify_api_key,
    hash_api_key,
    enforce_customer_rate_limit,
)


@app.get("/auth/me")
def get_customer_identity(
    response: Response,
    auth: dict = Depends(verify_api_key),
):
    if auth["type"] != "customer":
        raise HTTPException(
            status_code=403,
            detail="Customer access required",
        )

    response.headers["Cache-Control"] = "no-store"

    return {
        "customer_id": auth["customer_id"],
        "name": auth["name"],
        "monthly_limit": auth["monthly_limit"],
    }

@app.get("/usage")
def get_usage(
    response: Response,
    auth: dict = Depends(dashboard_auth),
):
    if auth["type"] != "customer":
        raise HTTPException(
            status_code=403,
            detail="Customer access required",
        )

    monthly_limit = auth["monthly_limit"]
    used = get_customer_usage(auth["customer_id"])

    response.headers["Cache-Control"] = "no-store"

    return {
        "status": "ok",
        "monthly_limit": monthly_limit,
        "used_requests": used,
        "remaining_requests": max(0, monthly_limit - used),
    }

@app.get("/config")
def config(_ = Depends(verify_api_key)):
    return {
        "hunter_configured": bool(HUNTER_API_KEY),
        "apollo_configured": bool(APOLLO_API_KEY),
        "pdl_configured": bool(PDL_API_KEY)
    }
@app.get("/stats")
def get_stats(auth: dict = Depends(dashboard_auth)):
    if DB_ENGINE == "postgres":
        with get_postgres_connection() as pg_conn:
            return get_postgres_stats(
                pg_conn,
                auth["type"],
                auth.get("customer_id"),
            )

    filters = (
        auth["type"],
        auth.get("customer_id"),
    )

    row = conn.execute(
        """
        SELECT
            COUNT(*),
            COUNT(CASE WHEN status = 'rejected' THEN 1 END),
            COUNT(CASE WHEN fallback_used = 1 THEN 1 END),
            COUNT(CASE WHEN status != 'rejected' THEN 1 END),
            COUNT(CASE WHEN status = 'success' THEN 1 END),
            COUNT(CASE WHEN status = 'mock' THEN 1 END),
            COUNT(CASE WHEN status = 'error' THEN 1 END),
            COALESCE(SUM(
                CASE WHEN status != 'rejected' THEN cost END
            ), 0),
            COALESCE(AVG(
                CASE WHEN status != 'rejected' THEN latency_ms END
            ), 0)
        FROM requests
        WHERE (? = 'system' OR customer_id = ?)
        """,
        filters,
    ).fetchone()

    provider_rows = conn.execute(
        """
        SELECT provider, COUNT(*)
        FROM requests
        WHERE provider IS NOT NULL
        AND (? = 'system' OR customer_id = ?)
        GROUP BY provider
        """,
        filters,
    ).fetchall()

    (
        total,
        rejected,
        fallback,
        completed,
        successful,
        mocked,
        failed,
        cost,
        latency,
    ) = row

    return {
        "status": "ok",
        "total_requests": total,
        "rejected_requests": rejected,
        "fallback_requests": fallback,
        "completed_requests": completed,
        "successful_requests": successful,
        "mock_requests": mocked,
        "failed_requests": failed,
        "success_rate": (
            round(successful / total * 100, 2)
            if total else 0
        ),
        "fallback_rate": (
            round(fallback / total * 100, 2)
            if total else 0
        ),
        "provider_usage": dict(provider_rows),
        "estimated_total_cost": round(float(cost), 2),
        "average_latency_ms": round(float(latency), 2),
    }



FRONTEND_DIST = (
    Path(__file__).resolve().parent / "frontend" / "dist"
)

if (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )


FRONTEND_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "report-uri /csp-report; "
    "report-to csp"
)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
@app.get("/website", include_in_schema=False)
@app.get("/website/", include_in_schema=False)
def serve_frontend():
    index = FRONTEND_DIST / "index.html"

    if not index.is_file():
        raise HTTPException(
            status_code=404,
            detail="Frontend not built",
        )

    headers = {
        "Cache-Control": "no-cache",
        "Content-Security-Policy": FRONTEND_CSP,
        "Reporting-Endpoints": 'csp="/csp-report"',
    }

    return FileResponse(
        index,
        headers=headers,
    )


@app.post(
    "/csp-report",
    include_in_schema=False,
    status_code=204,
)
async def receive_csp_report(request: Request):
    content_type = (
        request.headers.get("content-type", "")
        .split(";", 1)[0]
        .strip()
        .lower()
    )

    if content_type not in {
        "application/csp-report",
        "application/reports+json",
    }:
        return Response(
            status_code=415,
            headers={"Cache-Control": "no-store"},
        )

    # Avoid storing potentially sensitive browser report data.
    logger.info("CSP report received")

    return Response(
        status_code=204,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/favicon.svg", include_in_schema=False)
def serve_favicon():
    favicon = FRONTEND_DIST / "favicon.svg"

    if not favicon.is_file():
        raise HTTPException(status_code=404)

    return FileResponse(favicon, media_type="image/svg+xml")
