CREATE TABLE IF NOT EXISTS companies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('cliente', 'preparador', 'aprobador', 'ejecutor', 'analista')),
    company_id TEXT REFERENCES companies(id),
    password_salt BLOB NOT NULL CHECK (length(password_salt) = 16),
    password_hash BLOB NOT NULL CHECK (length(password_hash) = 32),
    CHECK ((role IN ('preparador', 'aprobador', 'ejecutor')) = (company_id IS NOT NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
) STRICT;

CREATE TABLE IF NOT EXISTS movements (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    ts_utc TEXT NOT NULL,
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents <> 0)
) STRICT;

CREATE INDEX IF NOT EXISTS movements_by_account ON movements(account_id, ts_utc);

CREATE TABLE IF NOT EXISTS transfers (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES accounts(id),
    destination_id TEXT NOT NULL REFERENCES accounts(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'posted')),
    CHECK (source_id <> destination_id)
) STRICT;

CREATE TABLE IF NOT EXISTS payroll_batches (
    id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES companies(id),
    prepared_by TEXT NOT NULL REFERENCES users(id),
    version INTEGER NOT NULL CHECK (version >= 1),
    status TEXT NOT NULL CHECK (status IN ('draft', 'pending_approval', 'approved', 'posted'))
) STRICT;

CREATE TABLE IF NOT EXISTS payroll_items (
    batch_id TEXT NOT NULL REFERENCES payroll_batches(id),
    beneficiary_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    PRIMARY KEY (batch_id, beneficiary_id)
) STRICT;

CREATE TABLE IF NOT EXISTS totp_credentials (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    secret TEXT NOT NULL,
    last_used_step INTEGER NOT NULL DEFAULT -1
) STRICT;

CREATE TABLE IF NOT EXISTS mfa_challenges (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    transfer_id TEXT NOT NULL REFERENCES transfers(id),
    source_id TEXT NOT NULL REFERENCES accounts(id),
    destination_id TEXT NOT NULL REFERENCES accounts(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1))
) STRICT;

CREATE INDEX IF NOT EXISTS mfa_by_transfer
    ON mfa_challenges(user_id, transfer_id, expires_at);

CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    ts_utc TEXT NOT NULL,
    run_id TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    source TEXT NOT NULL,
    phase TEXT NOT NULL,
    actor_id TEXT REFERENCES users(id),
    rol TEXT NOT NULL,
    action TEXT NOT NULL,
    object_id TEXT,
    decision TEXT NOT NULL CHECK (decision IN ('allowed', 'denied')),
    reason_code TEXT NOT NULL,
    resulting_state TEXT NOT NULL,
    amount_cents INTEGER,
    balance_before_cents INTEGER,
    balance_after_cents INTEGER,
    rows_returned INTEGER CHECK (rows_returned >= 0),
    version INTEGER CHECK (version > 0),
    distinct_approvals INTEGER CHECK (distinct_approvals >= 0),
    required_approvals INTEGER CHECK (required_approvals > 0),
    approved_sha256 TEXT CHECK (approved_sha256 IS NULL OR length(approved_sha256) = 64),
    observed_sha256 TEXT CHECK (observed_sha256 IS NULL OR length(observed_sha256) = 64)
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS audit_one_accepted_transfer_request
    ON audit_events(correlation_id)
    WHERE action = 'transfer_requested' AND decision = 'allowed';

CREATE INDEX IF NOT EXISTS audit_by_correlation ON audit_events(correlation_id, seq);

CREATE TABLE IF NOT EXISTS soc_reviews (
    analysis_id TEXT PRIMARY KEY,
    ts_utc TEXT NOT NULL,
    analyst_id TEXT NOT NULL REFERENCES users(id),
    correlation_id TEXT NOT NULL,
    model TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('correcto', 'requiere_correccion', 'evidencia_insuficiente')),
    note TEXT NOT NULL,
    event_id TEXT NOT NULL REFERENCES audit_events(event_id),
    guide_citation TEXT NOT NULL,
    verified_fact TEXT NOT NULL,
    summary TEXT NOT NULL,
    uncertainty TEXT NOT NULL,
    next_step TEXT NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS soc_reviews_by_correlation ON soc_reviews(correlation_id, ts_utc);

CREATE TABLE IF NOT EXISTS payroll_approvals (
    batch_id TEXT NOT NULL REFERENCES payroll_batches(id),
    version INTEGER NOT NULL CHECK (version > 0),
    approver_id TEXT NOT NULL REFERENCES users(id),
    approved_at_utc TEXT NOT NULL,
    content_sha256 TEXT CHECK (content_sha256 IS NULL OR length(content_sha256) = 64),
    PRIMARY KEY (batch_id, version, approver_id)
) STRICT;

CREATE TABLE IF NOT EXISTS payroll_ledger (
    batch_id TEXT PRIMARY KEY REFERENCES payroll_batches(id),
    version INTEGER NOT NULL CHECK (version > 0),
    executed_by TEXT NOT NULL REFERENCES users(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    posted_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS payroll_seals (
    batch_id TEXT NOT NULL REFERENCES payroll_batches(id),
    version INTEGER NOT NULL CHECK (version > 0),
    approved_sha256 TEXT NOT NULL CHECK (length(approved_sha256) = 64),
    PRIMARY KEY (batch_id, version)
) STRICT;

CREATE TABLE IF NOT EXISTS payroll_version_items (
    batch_id TEXT NOT NULL REFERENCES payroll_batches(id),
    version INTEGER NOT NULL CHECK (version > 0),
    beneficiary_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    PRIMARY KEY (batch_id, version, beneficiary_id)
) STRICT;
