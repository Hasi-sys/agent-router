# Agent Router

A FastAPI-based routing service that selects an enrichment provider based on requested capabilities, cost limits, and latency limits.

## Features

- Routes enrichment requests to the appropriate provider
- Supports cost-based fallback
- Supports latency-based fallback
- Rejects requests when no provider satisfies the constraints
- Tracks request history in SQLite
- Supports mock providers for development and testing
- Interactive FastAPI/Swagger API documentation

## Providers

- Hunter
- Apollo
- People Data Labs (PDL)

## Tech Stack

- Python
- FastAPI
- SQLite
- Uvicorn

## How to Run

1. Clone the repository
2. Install dependencies:

   pip install -r requirements.txt

3. Start the API:

   uvicorn main:app --reload --port 8002

4. Open the Swagger API documentation:

   http://127.0.0.1:8002/docs

## Running Tests

Install the project dependencies:

pip install -r requirements.txt

Run the automated test suite:

python -m pytest -v 

## Provider reliability

Agent Router supports multiple enrichment providers with capability-aware routing.

Current provider behavior:

- Hunter supports verified email and VP sales enrichment.
- Apollo supports organization enrichment, including employee count.
- PDL supports employee count when configured.
- Providers are considered live only when the required API key is configured.
- If a selected provider is unavailable, Agent Router attempts a compatible live fallback provider.
- If no compatible live fallback is available, Agent Router returns HTTP 502 with `provider_unavailable`.
- Mock data is not silently substituted for failed live providers.
- Cost and latency constraints are enforced before provider execution.


### Live provider coverage and fallback limitations

- Hunter supports verified_email and vp_sales.
- Apollo supports employee_count through live organization enrichment.
- PDL remains unconfigured for live use.
- Fallback selection requires a configured live provider that supports every requested capability.
- Hunter and Apollo currently have no overlapping supported capabilities, so cross-provider failover is not yet available.
- When a live provider fails and no compatible live fallback exists, Agent Router returns HTTP 502.
- Failed live requests must never silently return mock data.
- Apollo responses with missing organization or employee-count data currently return HTTP 502.
- Automated tests simulate provider responses and failures without consuming provider API credits.


## Customer Request Isolation

Agent Router supports customer-level request ownership.

- Each customer has a unique customer ID and API key.
- New customer enrichment requests are associated with their customer ID.
- GET /requests returns only the authenticated customer's requests.
- GET /requests/{request_id} restricts access to the request owner.
- Requests owned by other customers return HTTP 404.
- Historical requests without customer ownership are hidden from customer accounts.
- The system API key retains administrative access to request history.

### Security Testing

The customer-isolation regression tests verify:

- Customer A cannot access Customer B's requests.
- System administrator access remains available.
- Historical unowned requests remain inaccessible to customers.

Latest local verification: 48 automated tests passed.


## Customer API-Key Rotation

Agent Router supports secure customer API-key rotation.

- New API keys are generated using `secrets.token_urlsafe(32)`.
- Only the SHA-256 hash of the new key is stored.
- The previous API key becomes invalid immediately after rotation.
- Customer IDs, monthly limits, usage records, and request history are preserved.
- Inactive and nonexistent customers cannot rotate API keys.
- Rotation is currently an internal backend function, not a public API endpoint.
- The new plaintext key must be delivered securely to the authorized customer.

### Rotation Security Tests

Automated tests verify:
- Old-key invalidation and new-key authentication.
- Rejection of inactive and nonexistent customers.
- Preservation of monthly usage and request history.

Latest local verification: 52 tests passed.


### Administrator API-Key Rotation

Endpoint: POST /admin/customers/{customer_id}/rotate-key

- Requires the system administrator API key in the `x-api-key` header.
- Customer API keys cannot access this endpoint (HTTP 403).
- Missing or inactive customers return HTTP 404.
- Successful rotation invalidates the previous key immediately.
- The response contains the new API key, which must be delivered securely to the authorized customer.
- Existing customer IDs, usage records, and request history are preserved.

Security requirements before production use:
- Enforce HTTPS.
- Prevent caching of responses containing API keys.
- Restrict distribution of the system administrator key.
- Never log or expose plaintext API keys.
- Add auditing for administrator key-rotation events.

## PostgreSQL Database Migrations

Agent Router uses versioned PostgreSQL schema migrations.

### Apply migrations

Configure DATABASE_URL securely before running:

```powershell
python migrate_postgres.py --database agent_router
```

### Migration safeguards

- Database target validation
- Transaction rollback on migration failure
- Migration checksum validation
- Concurrent migration protection
- Previously applied migration detection
- Nonzero exit code on migration failure

### Backup and Recovery

Create a PostgreSQL custom-format backup using pg_dump.

Validate the backup archive using pg_restore --list.

Restore backups into an isolated database before
performing production recovery.

Verify restored table counts, record checksums,
constraints, and migration history.

Store backups securely outside the Git repository.
Never commit database backups or credentials.

### Verified Recovery Tests

- Empty database restoration
- Populated database restoration using synthetic records
- Record integrity across all five database tables
- Migration history preservation
- Main database migration execution
- Repeated migration execution protection

Production-scale recovery testing remains pending.


## Backend Security and Rate Limiting

### Security Controls

- API key authentication and SHA-256 customer key hashing.
- Constant-time system API key comparison.
- Customer-level request isolation.
- Administrative API authorization.
- Trusted host validation.
- Security response headers.
- Atomic customer quota enforcement.
- Configurable per-customer rate limiting.

### Configuration

AGENT_ROUTER_RATE_LIMIT_PER_MINUTE=60

AGENT_ROUTER_ALLOWED_HOSTS=localhost,127.0.0.1,testserver

Production deployments must configure their actual allowed
hostnames and enforce HTTPS.

### Rate Limiting

- Default limit: 60 requests per customer per minute.
- Fixed 60-second request windows.
- Atomic counters supported by SQLite and PostgreSQL.
- PostgreSQL counters shared across application workers.
- Excess requests return HTTP 429.
- Retry-After header indicates the remaining waiting time.
- System API keys are exempt from customer rate limits.
- Unauthenticated traffic requires separate edge protection.

### Automatic Maintenance

Rate-limit records older than 24 hours are eligible for
automatic deletion. The background cleanup task runs hourly
while the application is active.

### Database Migration 003

The 003_rate_limits.sql migration introduces:

- customer_rate_limits table.
- Composite primary key.
- Nonnegative request count constraint.
- Window timestamp index.
- PostgreSQL startup schema validation for the new table.

### Automated Test Isolation

SQLite automated tests use a temporary database instead
of the normal application database.

PostgreSQL verification scripts must target the dedicated
agent_router_fresh_test database.

### Verified Local Results

- 120 automated tests passed.
- Zero failed or skipped tests in the integration-enabled run.
- PostgreSQL concurrent rate limiting verified.
- Exactly 5 of 20 simultaneous requests accepted at a limit of 5.
- All 15 excess requests rejected.
- Database target safety checks verified.
- Rate-limit cleanup and transaction rollback verified.
- Missing required database columns correctly rejected.
- Dependency compatibility check passed.

### Known Limitations and Pending Validation

- Production deployment and HTTPS configuration remain pending.
- Production-scale load testing remains pending.
- Live external provider fallback requires verification.
- Fixed-window rate limiting permits boundary bursts.
- Security headers on unhandled server errors require verification.
- Active database cleanup thread shutdown requires verification.
- Backup and recovery verification must be repeated for migration 003.
- Starlette TestClient reports an HTTPX deprecation warning.
- HTTPX2 compatibility review remains pending.

Local verification does not constitute production certification.

### PostgreSQL Migration 003 Recovery Verification

Verified locally on November 30, 2026:

- Migration 003 backup created successfully.
- Backup archive contains all six database tables.
- Main database backup restored into an isolated database.
- All six table row counts and SHA-256 checksums matched.
- Restored database passed PostgreSQL startup validation.
- Restored rate limiting accepted three requests and rejected two.
- Three synthetic rate-limit records were committed.
- Populated recovery database was backed up and restored.
- All six table checksums matched after populated restoration.
- All three rate-limit records and six accumulated request counts recovered.
- Main application database was not overwritten.

Limitations:

- Recovery verification used local PostgreSQL and small datasets.
- Production-scale recovery and recovery time objectives remain unverified.
- The populated migration 003 test specifically verifies rate-limit records.
- Production backup scheduling and offsite storage remain deployment tasks.

## Backend Security, Reliability and Cost Accounting

### Production safeguards
- Production environment configuration validation.
- PostgreSQL required in production mode.
- Explicit trusted-host configuration.
- HTTP security headers and sanitized internal error responses.
- Customer-level rate limiting and per-process IP rate limiting.
- PostgreSQL connection and cleanup timeouts.
- Graceful shutdown of background cleanup operations.

### Provider reliability
- Validated employee-count responses from Apollo and PDL.
- Verified-email filtering for Hunter responses.
- VP-level sales title identification.
- Independent executive identification without exposing unverified email addresses.
- Production rejection of explicitly marked mock provider results.

### Provider cost accounting
- Cumulative estimated costs across attempted providers.
- Budget checks before fallback execution.
- Zero attempted cost when no provider is called.
- Estimated attempted costs preserved on provider failures.
- Durable cost persistence in SQLite and PostgreSQL.

### Verification completed on December 1, 2026
- 150 pytest tests passed with PostgreSQL integration enabled.
- Zero failed or skipped tests in that run.
- PostgreSQL cost persistence verified through separate database connections.
- Successful fallback API integration verified using simulated providers.
- Temporary verification records removed.
- Python compilation and Git whitespace checks passed.

### Known limitations
- Configured provider costs are estimates, not reconciled provider invoices.
- Cumulative latency enforcement remains pending.
- Live PDL integration remains unverified.
- Additional PostgreSQL failure-path and customer-authenticated integration coverage is required.
- IP rate limiting is process-local; distributed enforcement remains pending.
- Production deployment and production-scale reliability remain unverified.
- One Starlette TestClient dependency deprecation warning remains under review.

## Provider Latency Protection

Agent Router supports:

- Cumulative estimated latency budgeting across provider attempts.
- Dynamic network timeouts based on remaining latency budget.
- Rejection of provider results exceeding the latency budget.
- Prevention of fallback attempts after budget exhaustion.
- Estimated cost accounting for attempted providers.
- Actual provider execution latency measurement.
- SQLite and PostgreSQL latency persistence.
- Actual latency retrieval through request history endpoints.

### Latency Fields

- `max_latency_ms`: Customer-defined latency budget.
- `latency_ms`: Estimated provider latency.
- `actual_provider_latency_ms`: Measured execution latency.

PostgreSQL migration 004 adds measured latency storage.
Historical records retain NULL for previously unmeasured latency.

Network timeouts do not guarantee absolute execution deadlines.
Provider costs remain estimates rather than actual invoices.

### Verification

- 158 automated tests passed.
- Zero failed or skipped tests.
- PostgreSQL integration testing enabled.
- Migration 004 applied to local and test databases.
- SQLite and PostgreSQL latency persistence verified.