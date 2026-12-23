-- Notifications: the kinds of message the app sends, each user's per-channel preferences, the
-- transactional outbox the worker sends from, and open alerts.

-- The kinds of message the app sends. One list, used by preferences, the outbox and alerts.
CREATE TABLE IF NOT EXISTS notification_kinds (
    kind        TEXT     PRIMARY KEY,
    -- ignores quiet hours; admins always get it
    is_urgent   BOOLEAN  NOT NULL DEFAULT FALSE,
    -- has open/closed rows in alerts (false = one-off email)
    is_alert    BOOLEAN  NOT NULL DEFAULT TRUE,
    description TEXT     NOT NULL
);

-- Every kind the app sends. A re-run never overwrites them.
INSERT INTO notification_kinds (kind, is_urgent, is_alert, description) VALUES
    ('hold_expiring',   false, true,  'A hold ends within alert_hold_expiring_hours'),
    ('hold_expired',    false, true,  'A hold expired and its rolls were released'),
    ('dispatch_review', true,  true,  'A dispatch has a swap waiting for an admin'),
    ('recon_waiting',   false, true,  'A packing-list reconciliation has open differences'),
    ('count_waiting',   false, true,  'A stock count is closed and waiting for approval'),
    ('low_stock',       false, true,  'Free stock fell below a low-stock level'),
    ('integrity',       true,  true,  'The integrity check found a problem'),
    ('override_used',   false, false, 'An admin override was used'),
    ('security',        true,  false, '2FA changed or reset, or a new admin login'),
    ('digest',          false, false, 'The daily digest'),
    ('offer',           false, false, 'An offer PDF sent to a customer'),
    ('test',            true,  false, 'A test email a user asked for, to check emails reach them')
ON CONFLICT (kind) DO NOTHING;


-- What each user wants, per channel. No row = the default (email on, WhatsApp off); urgent kinds
-- always go by email.
CREATE TABLE IF NOT EXISTS notification_prefs (
    user_id    BIGINT       NOT NULL REFERENCES users (id),
    kind       TEXT         NOT NULL REFERENCES notification_kinds (kind),
    channel    TEXT         NOT NULL CHECK (channel IN ('email', 'whatsapp')),
    enabled    BOOLEAN      NOT NULL,
    updated_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    PRIMARY KEY (user_id, kind, channel)
);


-- Transactional outbox: written in the same transaction as the change that causes the message,
-- sent later by the worker through the channel's sender (email: SES or SMTP; WhatsApp later).
-- At least once: a rare duplicate, never a loss.
CREATE TABLE IF NOT EXISTS notification_outbox (
    id              BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind            TEXT         NOT NULL REFERENCES notification_kinds (kind),
    channel         TEXT         NOT NULL DEFAULT 'email' CHECK (channel IN ('email', 'whatsapp')),
    -- the template that renders it: 'security_new_device', 'hold_expiring' …
    template        TEXT         NOT NULL CHECK (template ~ '^[a-z][a-z0-9_]*$'),
    -- NULL = not a user (a customer's offer email)
    to_user_id      BIGINT       REFERENCES users (id),
    -- resolved when the row is written: an email address, or an E.164 phone for WhatsApp
    to_address      TEXT         NOT NULL,
    -- the email subject; for WhatsApp a short title for the log
    subject         TEXT         NOT NULL,
    -- template data, links, attachment file keys
    payload         JSONB        NOT NULL,
    -- the same message is never queued twice: 'alert:42:email', 'digest:2026-12-19:user:5'
    dedupe_key      TEXT         NOT NULL UNIQUE,
    -- expired = not sent before expires_at, so no longer worth sending
    status          TEXT         NOT NULL DEFAULT 'pending'
                                 CHECK (status IN ('pending', 'sending', 'sent', 'dead', 'expired')),
    attempts        SMALLINT     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    -- when the worker may (re)try: now, after quiet hours, after back-off, or after a 'sending'
    -- lease runs out (a worker that crashed mid-send)
    next_attempt_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- NULL = always worth sending; otherwise a message still unsent at this time is dropped
    expires_at      TIMESTAMPTZ,
    last_error      TEXT,
    -- the provider's message id (SES, WhatsApp)
    provider_msg_id TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    sent_at         TIMESTAMPTZ,

    CHECK ((status = 'sent') = (sent_at IS NOT NULL)),
    CHECK (status <> 'dead' OR last_error IS NOT NULL),
    CHECK (expires_at IS NULL OR expires_at > created_at)
);

-- The worker's poll (only due rows are in this index, so it stays tiny):
--   SELECT * FROM notification_outbox
--   WHERE status IN ('pending', 'sending') AND next_attempt_at <= now()
--   ORDER BY next_attempt_at LIMIT 20 FOR UPDATE SKIP LOCKED;
CREATE INDEX IF NOT EXISTS notification_outbox_due_idx
    ON notification_outbox (next_attempt_at)
    WHERE status IN ('pending', 'sending');

-- A user's messages, newest first.
CREATE INDEX IF NOT EXISTS notification_outbox_user_idx
    ON notification_outbox (to_user_id, created_at DESC);

-- Messages that gave up.
CREATE INDEX IF NOT EXISTS notification_outbox_dead_idx
    ON notification_outbox (created_at) WHERE status = 'dead';

-- Finished messages, for the nightly clean-up.
CREATE INDEX IF NOT EXISTS notification_outbox_done_idx
    ON notification_outbox (created_at) WHERE status IN ('sent', 'expired');


-- "Send once until it recovers": one open row per alert subject. When the condition clears
-- the row is closed; if it comes back, a new row (and a new email) is opened.
CREATE TABLE IF NOT EXISTS alerts (
    id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        TEXT         NOT NULL REFERENCES notification_kinds (kind),
    -- 'hold:226', 'dispatch:1283', 'level:12', 'count:9'
    subject_key TEXT         NOT NULL,
    -- the line shown under the bell
    title       TEXT         NOT NULL,
    state       TEXT         NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'closed')),
    opened_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    closed_at   TIMESTAMPTZ,
    -- e.g. {"available_kg": 1850, "level_kg": 3000}
    last_value  JSONB,

    CHECK ((state = 'closed') = (closed_at IS NOT NULL)),
    CHECK (closed_at IS NULL OR closed_at >= opened_at)
);

-- One open alert per kind and subject.
CREATE UNIQUE INDEX IF NOT EXISTS alerts_one_open_per_subject
    ON alerts (kind, subject_key) WHERE state = 'open';

-- Open alerts, newest first (the bell).
CREATE INDEX IF NOT EXISTS alerts_open_idx
    ON alerts (opened_at DESC) WHERE state = 'open';
