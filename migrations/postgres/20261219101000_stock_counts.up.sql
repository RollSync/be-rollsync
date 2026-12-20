-- Stock counts (full or cycle count, SC-000009): the count, every scan made in
-- it, and the variance frozen when it is closed.

CREATE SEQUENCE IF NOT EXISTS count_no_seq;

-- Scope columns: NULL = "any"; all NULL = a full count. Location is a prefix: 'A' covers A-01, A-02...
CREATE TABLE IF NOT EXISTS stock_counts (
    id                BIGINT         GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    count_no          TEXT           NOT NULL UNIQUE
                                     DEFAULT ('SC-' || lpad(nextval('count_no_seq')::text, 6, '0')),
    status            TEXT           NOT NULL DEFAULT 'open'
                                     CHECK (status IN ('open', 'closed', 'approved', 'cancelled')),
    scope_location    TEXT           CHECK (btrim(scope_location) <> ''),
    scope_film        TEXT           REFERENCES films (name) ON UPDATE CASCADE,
    scope_treatment   TEXT           REFERENCES treatments (name) ON UPDATE CASCADE,
    scope_micron      NUMERIC(5, 1)  CHECK (scope_micron > 0),
    scope_width_mm    NUMERIC(6, 1)  CHECK (scope_width_mm > 0),
    -- counters see only their own tally
    is_blind          BOOLEAN        NOT NULL DEFAULT TRUE,
    -- a recount of disputed rolls
    recount_of_id     BIGINT         REFERENCES stock_counts (id),
    notes             TEXT,
    client_request_id UUID           UNIQUE,
    started_by        BIGINT         NOT NULL REFERENCES users (id),
    started_at        TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    closed_by         BIGINT         REFERENCES users (id),
    closed_at         TIMESTAMPTZ,
    approved_by       BIGINT         REFERENCES users (id),
    approved_at       TIMESTAMPTZ,
    cancelled_by      BIGINT         REFERENCES users (id),
    cancelled_at      TIMESTAMPTZ,
    cancel_reason     TEXT,
    version           INTEGER        NOT NULL DEFAULT 1,

    CHECK (closed_at IS NULL OR closed_at > started_at),
    CHECK ((closed_at IS NULL) = (closed_by IS NULL)),
    CHECK (status NOT IN ('closed', 'approved') OR closed_at IS NOT NULL),
    CHECK (status <> 'open' OR closed_at IS NULL),
    CHECK (approved_at IS NULL OR approved_at >= closed_at),
    CHECK ((status = 'approved') = (approved_at IS NOT NULL AND approved_by IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    CHECK (recount_of_id <> id)
);

-- Only one count can be open at a time: the index is on a constant, so a second open row clashes.
CREATE UNIQUE INDEX IF NOT EXISTS stock_counts_one_open
    ON stock_counts ((TRUE)) WHERE status = 'open';

-- Counts, newest first.
CREATE INDEX IF NOT EXISTS stock_counts_started_idx
    ON stock_counts (started_at DESC);


-- Every scan in a count (append-only). The same roll may be scanned more than once
-- (two counters covering one bay); the results table counts it once.
CREATE TABLE IF NOT EXISTS stock_count_lines (
    id                BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    count_id          BIGINT       NOT NULL REFERENCES stock_counts (id),
    -- a retried scan is stored once
    client_scan_id    UUID         NOT NULL UNIQUE,
    raw_code          TEXT         NOT NULL,
    code_key          TEXT         GENERATED ALWAYS AS (roll_code_key(raw_code)) STORED,
    -- NULL = unknown barcode. SET NULL: if a mistaken inward is cancelled while a count is open,
    -- the scan stays as evidence and becomes an unknown code.
    roll_id           BIGINT       REFERENCES rolls (id) ON DELETE SET NULL,
    -- the bay label the counter scanned or picked
    location_scanned  TEXT,
    counted_by        BIGINT       NOT NULL REFERENCES users (id),
    device_label      TEXT,
    device_scanned_at TIMESTAMPTZ,
    scanned_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- The scans of a count, by roll.
CREATE INDEX IF NOT EXISTS stock_count_lines_count_idx
    ON stock_count_lines (count_id, roll_id);

-- "My tally".
CREATE INDEX IF NOT EXISTS stock_count_lines_counter_idx
    ON stock_count_lines (count_id, counted_by);


-- Scans are accepted only while the count is open. The FOR SHARE lock makes "close" wait for
-- scans in flight, so the results worked out at close never miss one.
CREATE OR REPLACE FUNCTION count_lines_require_open_count() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
DECLARE
    st text;
BEGIN
    SELECT status INTO st FROM stock_counts WHERE id = NEW.count_id FOR SHARE;
    IF st IS DISTINCT FROM 'open' THEN
        RAISE EXCEPTION 'stock count % is not open', NEW.count_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER count_lines_require_open_count
    BEFORE INSERT ON stock_count_lines
    FOR EACH ROW EXECUTE FUNCTION count_lines_require_open_count();


-- The variance, frozen when the count is closed (the expected set depends on the moment of
-- closing, and the admin's decisions must sit on stable rows). GET /stock-counts/{id}/variance.
CREATE TABLE IF NOT EXISTS stock_count_results (
    id                BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    count_id          BIGINT       NOT NULL REFERENCES stock_counts (id),
    -- NULL = unknown barcode
    roll_id           BIGINT       REFERENCES rolls (id),
    -- the unknown code (when roll_id is NULL)
    code_key          TEXT,
    result            TEXT         NOT NULL CHECK (result IN ('matched', 'missing', 'unexpected',
                                                              'wrong_location', 'left_during_count')),
    status_at_close   TEXT         CHECK (status_at_close IN ('available', 'on_hold', 'dispatched',
                                                              'written_off', 'missing')),
    expected_location TEXT,
    scanned_location  TEXT,
    first_scan_id     BIGINT       REFERENCES stock_count_lines (id),
    -- what the admin approved. no_change also covers "make it a task" (a dispatched roll that
    -- turned up, an unknown barcode): those are never changed automatically.
    decision          TEXT         CHECK (decision IN ('mark_missing', 'write_off', 'restore',
                                                       'update_location', 'no_change')),
    decided_by        BIGINT       REFERENCES users (id),
    decided_at        TIMESTAMPTZ,
    note              TEXT,

    CHECK ((roll_id IS NULL) = (code_key IS NOT NULL)),
    CHECK (roll_id IS NOT NULL OR result = 'unexpected'),
    CHECK ((result = 'missing') = (first_scan_id IS NULL)),
    -- which decision fits which result
    CHECK (decision IS NULL OR CASE result
        WHEN 'missing'        THEN decision IN ('mark_missing', 'write_off', 'no_change')
        WHEN 'unexpected'     THEN decision IN ('restore', 'no_change')
        WHEN 'wrong_location' THEN decision IN ('update_location', 'no_change')
        ELSE FALSE END),
    CHECK (roll_id IS NOT NULL OR decision IS NULL OR decision = 'no_change'),
    CHECK ((decision IS NULL) = (decided_at IS NULL) AND (decision IS NULL) = (decided_by IS NULL))
);

-- A roll appears once per count's results.
CREATE UNIQUE INDEX IF NOT EXISTS stock_count_results_roll_uq
    ON stock_count_results (count_id, roll_id) WHERE roll_id IS NOT NULL;

-- An unknown code appears once per count's results.
CREATE UNIQUE INDEX IF NOT EXISTS stock_count_results_code_uq
    ON stock_count_results (count_id, code_key) WHERE roll_id IS NULL;

-- A count's results by result.
CREATE INDEX IF NOT EXISTS stock_count_results_result_idx
    ON stock_count_results (count_id, result);
