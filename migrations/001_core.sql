CREATE TABLE tenants (
    id text PRIMARY KEY,
    key_hash text UNIQUE NOT NULL
);
CREATE TABLE plans (
    name text PRIMARY KEY,
    calls_limit integer NOT NULL CHECK (calls_limit > 0),
    tokens_limit integer NOT NULL CHECK (tokens_limit > 0)
);
INSERT INTO plans VALUES ('Free',1000,100000), ('Pro',10000,1000000);

CREATE TABLE subscriptions (
    tenant text PRIMARY KEY REFERENCES tenants,
    plan text NOT NULL REFERENCES plans DEFAULT 'Free',
    status text NOT NULL DEFAULT 'active',
    stripe_id text UNIQUE
);
CREATE TABLE usage_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant text NOT NULL REFERENCES tenants,
    request_key text NOT NULL,
    counts jsonb NOT NULL,
    tokens integer NOT NULL CHECK (tokens >= 0),
    cost_microusd bigint NOT NULL CHECK (cost_microusd >= 0),
    occurred_at timestamptz NOT NULL,
    UNIQUE (tenant, request_key)
);
CREATE INDEX by_month ON usage_events (tenant, occurred_at DESC);
CREATE TABLE alert_jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant text NOT NULL REFERENCES tenants,
    period date NOT NULL,
    plan text NOT NULL REFERENCES plans,
    metric text NOT NULL,
    threshold integer NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    due timestamptz NOT NULL DEFAULT now(),
    state text NOT NULL DEFAULT 'pending',
    message text,
    UNIQUE (tenant, period, plan, metric, threshold)
);
CREATE INDEX ready_jobs ON alert_jobs (due) WHERE state='pending';
