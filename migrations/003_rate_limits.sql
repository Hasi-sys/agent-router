CREATE TABLE IF NOT EXISTS customer_rate_limits (
    customer_id TEXT NOT NULL,
    window_start BIGINT NOT NULL,
    request_count INTEGER NOT NULL DEFAULT 0,

    PRIMARY KEY (customer_id, window_start),

    CHECK (request_count >= 0)
);

CREATE INDEX IF NOT EXISTS idx_customer_rate_limits_window
ON customer_rate_limits (window_start);