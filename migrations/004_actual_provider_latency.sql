ALTER TABLE requests
ADD COLUMN actual_provider_latency_ms INTEGER
CHECK (actual_provider_latency_ms >= 0);