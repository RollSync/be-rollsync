-- Users, server-side login sessions, failed-login counters, authenticator-app
-- (TOTP) secrets and single-use recovery codes.

CREATE TABLE IF NOT EXISTS users (
    id                   BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email                TEXT         NOT NULL,
    full_name            TEXT         NOT NULL,
    role                 TEXT         NOT NULL CHECK (role IN ('admin', 'staff', 'viewer')),
    -- bcrypt
    password_hash        TEXT         NOT NULL,
    -- users are never deleted
    is_active            BOOLEAN      NOT NULL DEFAULT TRUE,
    must_change_password BOOLEAN      NOT NULL DEFAULT TRUE,
    last_login_at        TIMESTAMPTZ,
    -- mobile number in E.164 form ('+919812345678'), for WhatsApp messages
    phone                TEXT         CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),
    -- when the user agreed to get WhatsApp messages (WhatsApp requires an explicit opt-in)
    whatsapp_opt_in_at   TIMESTAMPTZ,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CHECK (whatsapp_opt_in_at IS NULL OR phone IS NOT NULL)
);

-- One account per email, ignoring case.
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uq
    ON users (lower(email));


-- Server-side login sessions. The cookie holds a random token; only its SHA-256 is stored.
CREATE TABLE IF NOT EXISTS sessions (
    id              BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         BIGINT       NOT NULL REFERENCES users (id),
    token_hash      BYTEA        NOT NULL UNIQUE,
    -- none     = the user has no 2FA (an admin in this state may only reach the 2FA setup page)
    -- pending  = password accepted, waiting for the 6-digit code (5 minutes)
    -- verified = code accepted; mfa_verified_at is refreshed by every later code (step-up)
    mfa_state       TEXT         NOT NULL DEFAULT 'none' CHECK (mfa_state IN ('none', 'pending', 'verified')),
    mfa_verified_at TIMESTAMPTZ,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    last_seen_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ  NOT NULL,
    revoked_at      TIMESTAMPTZ,
    -- wrong 2FA codes in this session; 5 end it
    mfa_failures    SMALLINT     NOT NULL DEFAULT 0 CHECK (mfa_failures >= 0),
    -- first scan from this session: it then ends after scan_idle_minutes idle
    scanned_at      TIMESTAMPTZ,
    ip              INET,
    user_agent      TEXT,

    CHECK ((mfa_state = 'verified') = (mfa_verified_at IS NOT NULL))
);

-- A user's live (not revoked) sessions.
CREATE INDEX IF NOT EXISTS sessions_user_active_idx
    ON sessions (user_id) WHERE revoked_at IS NULL;

-- Nightly clean-up of sessions stuck waiting for a 2FA code.
CREATE INDEX IF NOT EXISTS sessions_mfa_pending_idx
    ON sessions (created_at) WHERE mfa_state = 'pending';


-- Wrong passwords per email and IP. 5 lock that pair for 15 minutes; another IP can still
-- sign in, so nobody can lock an admin out from the internet. Unknown emails are counted too.
-- A successful login deletes its pair; an admin's Unlock deletes every pair for the email.
CREATE TABLE IF NOT EXISTS login_failures (
    -- lower-case and trimmed
    email          TEXT         NOT NULL CHECK (email = lower(btrim(email))),
    ip             INET         NOT NULL,
    failures       SMALLINT     NOT NULL DEFAULT 1 CHECK (failures > 0),
    -- the count restarts 15 minutes after this
    last_failed_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    locked_until   TIMESTAMPTZ,

    PRIMARY KEY (email, ip)
);

-- Nightly clean-up of pairs with no recent failure.
CREATE INDEX IF NOT EXISTS login_failures_last_failed_idx
    ON login_failures (last_failed_at);


-- One authenticator-app (TOTP) secret per user. A 2FA reset deletes the row: it is a
-- credential, like a password hash, and an old secret must never work again.
-- The reset itself is kept in audit_log and emailed.
CREATE TABLE IF NOT EXISTS user_mfa (
    user_id          BIGINT       PRIMARY KEY REFERENCES users (id),
    -- AES-GCM; the key is in SSM / .env, never in the DB
    secret_encrypted BYTEA        NOT NULL,
    -- which app key encrypted it (key rotation)
    key_version      SMALLINT     NOT NULL DEFAULT 1,
    -- NULL = setup started, first code not yet confirmed
    enabled_at       TIMESTAMPTZ,
    -- TOTP time step of the last accepted code: a code from the same or an older step
    -- is refused, so a code can't be replayed
    last_used_step   BIGINT       CHECK (last_used_step > 0),
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);


-- Ten single-use recovery codes, shown once. Stored as HMAC-SHA256(code, server pepper):
-- the codes are long and random, so a keyed hash is as safe as bcrypt here, and it lets the
-- database look a code up directly and keep codes unique per user.
CREATE TABLE IF NOT EXISTS user_recovery_codes (
    id         BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    BIGINT       NOT NULL REFERENCES users (id),
    code_hash  BYTEA        NOT NULL CHECK (octet_length(code_hash) = 32),
    created_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- set when the code is spent
    used_at    TIMESTAMPTZ,
    -- set when a new batch replaces this one
    revoked_at TIMESTAMPTZ,

    UNIQUE (user_id, code_hash),
    CHECK (used_at IS NULL OR revoked_at IS NULL)
);

-- The codes a user can still spend.
CREATE INDEX IF NOT EXISTS user_recovery_codes_usable_idx
    ON user_recovery_codes (user_id) WHERE used_at IS NULL AND revoked_at IS NULL;
