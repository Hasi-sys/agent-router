-- Customer browser sessions.
-- Only hashed session tokens are persisted.

CREATE TABLE public.customer_sessions (
    session_token_hash TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL
        REFERENCES public.customers(customer_id)
        ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL
        DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,

    CONSTRAINT customer_sessions_token_hash_format
        CHECK (session_token_hash ~ '^[0-9a-f]{64}$'),

    CONSTRAINT customer_sessions_valid_expiry
        CHECK (expires_at > created_at)
);

CREATE INDEX idx_customer_sessions_customer_id
    ON public.customer_sessions (customer_id);

CREATE INDEX idx_customer_sessions_expires_at
    ON public.customer_sessions (expires_at);

-- Revoke existing browser sessions after credential changes
-- or customer deactivation.

CREATE FUNCTION public.revoke_customer_browser_sessions()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    DELETE FROM public.customer_sessions
    WHERE customer_id = NEW.customer_id;

    RETURN NEW;
END;
$$;

CREATE TRIGGER customer_sessions_revoke_on_change
AFTER UPDATE OF api_key_hash, active
ON public.customers
FOR EACH ROW
WHEN (
    OLD.api_key_hash IS DISTINCT FROM NEW.api_key_hash
    OR (
        OLD.active IS DISTINCT FROM NEW.active
        AND NEW.active <> 1
    )
)
EXECUTE FUNCTION public.revoke_customer_browser_sessions();
