CREATE TABLE checkout_sessions (
    id text PRIMARY KEY,
    tenant text NOT NULL REFERENCES tenants,
    expires_at timestamptz NOT NULL,
    completed boolean NOT NULL DEFAULT false,
    url text NOT NULL
);
CREATE INDEX open_checkout ON checkout_sessions (tenant,expires_at) WHERE NOT completed;
CREATE TABLE stripe_events (
    id text PRIMARY KEY,
    kind text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);
