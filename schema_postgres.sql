CREATE TABLE leads (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    source TEXT NOT NULL DEFAULT 'website',
    need TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    estimated_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    won_value DOUBLE PRECISION NOT NULL DEFAULT 0,
    recovered INTEGER NOT NULL DEFAULT 0,
    consent_sms INTEGER NOT NULL DEFAULT 0,
    consent_at TEXT,
    consent_source TEXT,
    opted_out INTEGER NOT NULL DEFAULT 0,
    last_inbound_at TEXT,
    last_outbound_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE tasks (
    id BIGSERIAL PRIMARY KEY,
    lead_id BIGINT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE messages (
    id BIGSERIAL PRIMARY KEY,
    lead_id BIGINT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'outbound',
    task_kind TEXT,
    body TEXT NOT NULL,
    delivery TEXT NOT NULL,
    provider_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE accounts (
    id BIGSERIAL PRIMARY KEY,
    company_name TEXT NOT NULL,
    admin_email TEXT NOT NULL UNIQUE,
    plan TEXT NOT NULL DEFAULT 'pilot',
    stripe_customer_id TEXT,
    stripe_subscription_id TEXT,
    billing_status TEXT NOT NULL DEFAULT 'unconfigured',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE audit_events (
    id BIGSERIAL PRIMARY KEY,
    event_type TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE stripe_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    processed_at TEXT NOT NULL
);
CREATE INDEX tasks_due_idx ON tasks(status, due_at);
CREATE INDEX leads_status_idx ON leads(status);
CREATE INDEX leads_phone_idx ON leads(phone);
CREATE INDEX messages_lead_idx ON messages(lead_id, created_at);
