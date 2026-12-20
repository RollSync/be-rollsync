-- Scan to dispatch: loading lists (L-000123), the rolls the office added to a
-- list, every scan made on a list, and the triggers that keep scans in step
-- with their list's status.

CREATE SEQUENCE IF NOT EXISTS load_no_seq;

-- A truck being loaded for one customer, usually from a hold. Scanning never changes a roll's
-- status; only Finalize does, through the normal dispatch transaction.
--   open      -> phones are scanning
--   loaded    -> the phone pressed "Finish loading", the invoice isn't in yet; no more scans,
--                nothing in stock changed, but the rolls stay locked to this list
--   finalized -> turned into a dispatch (from open directly if the invoice was already entered)
--   abandoned -> given up (a person, or the worker after load_abandon_hours for an OPEN list)
-- "Active" (open or loaded) lists are the ones that lock their rolls.
CREATE TABLE IF NOT EXISTS dispatch_loads (
    id                BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_no           TEXT         NOT NULL UNIQUE
                                   DEFAULT ('L-' || lpad(nextval('load_no_seq')::text, 6, '0')),
    customer_id       BIGINT       NOT NULL REFERENCES customers (id),
    -- the hold being loaded, if any
    hold_id           BIGINT,
    status            TEXT         NOT NULL DEFAULT 'open'
                                   CHECK (status IN ('open', 'loaded', 'finalized', 'abandoned')),
    -- invoice details: the office may fill them in before, during or after loading
    invoice_no        TEXT         CHECK (invoice_no ~ '^[A-Za-z0-9/-]{1,16}$'),
    dispatch_date     DATE,
    transporter       TEXT,
    vehicle_no        TEXT,
    lr_no             TEXT,
    notes             TEXT,
    client_request_id UUID         UNIQUE,
    opened_by         BIGINT       NOT NULL REFERENCES users (id),
    opened_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- last scan or edit (idle-abandon job)
    last_activity_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- who pressed "Finish loading"
    loaded_by         BIGINT       REFERENCES users (id),
    loaded_at         TIMESTAMPTZ,
    finalized_by      BIGINT       REFERENCES users (id),
    finalized_at      TIMESTAMPTZ,
    -- NULL with abandoned_at = the worker did it
    abandoned_by      BIGINT       REFERENCES users (id),
    abandoned_at      TIMESTAMPTZ,
    abandon_reason    TEXT,
    version           INTEGER      NOT NULL DEFAULT 1,

    -- the hold must belong to the same customer
    FOREIGN KEY (hold_id, customer_id) REFERENCES holds (id, customer_id),
    -- target of dispatches' "same customer" foreign key
    UNIQUE (id, customer_id),
    CHECK ((loaded_at IS NULL) = (loaded_by IS NULL)),
    CHECK (status <> 'loaded' OR loaded_at IS NOT NULL),
    CHECK (status <> 'open'   OR loaded_at IS NULL),
    CHECK ((status = 'finalized') = (finalized_at IS NOT NULL)),
    CHECK ((finalized_at IS NULL) = (finalized_by IS NULL)),
    CHECK (status <> 'finalized' OR (invoice_no IS NOT NULL AND dispatch_date IS NOT NULL)),
    CHECK ((status = 'abandoned') = (abandoned_at IS NOT NULL)),
    CHECK (loaded_at    IS NULL OR loaded_at    >= opened_at),
    CHECK (finalized_at IS NULL OR finalized_at >= coalesce(loaded_at, opened_at)),
    CHECK (abandoned_at IS NULL OR abandoned_at >= opened_at)
);

-- Active lists by last activity (idle-abandon job).
CREATE INDEX IF NOT EXISTS dispatch_loads_active_idx
    ON dispatch_loads (status, last_activity_at) WHERE status IN ('open', 'loaded');

-- A customer's lists, newest first.
CREATE INDEX IF NOT EXISTS dispatch_loads_customer_idx
    ON dispatch_loads (customer_id, opened_at DESC);

-- One truck at a time per hold, so two phones never load the same hold onto two lists.
CREATE UNIQUE INDEX IF NOT EXISTS dispatch_loads_one_active_per_hold
    ON dispatch_loads (hold_id)
    WHERE status IN ('open', 'loaded') AND hold_id IS NOT NULL;


-- Available rolls the office added to the list besides the hold's own rolls. A plan only:
-- they are not locked until scanned.
CREATE TABLE IF NOT EXISTS dispatch_load_rolls (
    load_id    BIGINT       NOT NULL REFERENCES dispatch_loads (id),
    -- CASCADE: only a cancelled inward deletes rolls
    roll_id    BIGINT       NOT NULL REFERENCES rolls (id) ON DELETE CASCADE,
    added_by   BIGINT       NOT NULL REFERENCES users (id),
    added_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    removed_at TIMESTAMPTZ,

    PRIMARY KEY (load_id, roll_id)
);


-- Every scan attempt on a loading list, including repeats and reds, so a retried request
-- (same client_scan_id) gets exactly the first answer back.
CREATE TABLE IF NOT EXISTS dispatch_load_scans (
    id                BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_id           BIGINT       NOT NULL REFERENCES dispatch_loads (id),
    -- made on the phone. Unique across all lists, so a retry can never land on another
    -- list by mistake
    client_scan_id    UUID         NOT NULL UNIQUE,
    -- exactly what the scanner or camera read
    raw_code          TEXT         NOT NULL,
    code_key          TEXT         GENERATED ALWAYS AS (roll_code_key(raw_code)) STORED,
    -- NULL = unknown barcode
    roll_id           BIGINT       REFERENCES rolls (id),
    result            TEXT         NOT NULL CHECK (result IN ('green', 'amber', 'red')),
    -- green: in_hold, on_list; amber: swap, repeat; red: everything else
    reason            TEXT         NOT NULL CHECK (reason IN (
                                       'in_hold', 'on_list',
                                       'swap', 'repeat',
                                       'unknown', 'dispatched', 'written_off', 'missing',
                                       'other_spec', 'other_load', 'other_customer_hold')),
    -- true = this scan put the roll on the truck (green, an accepted swap, or an admin override)
    on_load           BOOLEAN      NOT NULL,
    -- the held roll this one replaces
    swap_for_roll_id  BIGINT       REFERENCES rolls (id),
    swap_reason       TEXT         CHECK (swap_reason IN ('not_reachable', 'damaged', 'other')),
    swap_note         TEXT,
    -- admin override of "held for another customer"
    override_by       BIGINT       REFERENCES users (id),
    override_reason   TEXT,
    -- copy of "the list is open or loaded", kept by triggers
    load_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    scanned_by        BIGINT       NOT NULL REFERENCES users (id),
    -- "Imran's phone", "Scanner 2"
    device_label      TEXT,
    -- phone clock (it may have queued the scan offline)
    device_scanned_at TIMESTAMPTZ,
    -- server clock: the one that counts
    scanned_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    removed_by        BIGINT       REFERENCES users (id),
    removed_at        TIMESTAMPTZ,
    removed_reason    TEXT,

    CHECK (CASE result WHEN 'green' THEN reason IN ('in_hold', 'on_list')
                       WHEN 'amber' THEN reason IN ('swap', 'repeat')
                       ELSE reason NOT IN ('in_hold', 'on_list', 'swap', 'repeat') END),
    CHECK (result <> 'green' OR on_load),
    CHECK (reason <> 'repeat' OR NOT on_load),
    CHECK ((reason = 'unknown') = (roll_id IS NULL)),
    -- a red scan is on the truck only through an admin override of another customer's hold
    CHECK (result <> 'red' OR NOT on_load OR (reason = 'other_customer_hold' AND override_by IS NOT NULL)),
    CHECK ((override_by IS NULL) = (override_reason IS NULL)),
    -- an accepted swap names the held roll it replaces and why, and is never that same roll
    CHECK ((reason = 'swap' AND on_load) = (swap_for_roll_id IS NOT NULL AND swap_reason IS NOT NULL)),
    CHECK (swap_for_roll_id <> roll_id),
    CHECK (swap_reason <> 'other' OR swap_note IS NOT NULL),
    CHECK ((removed_at IS NULL) = (removed_reason IS NULL) AND (removed_at IS NULL) = (removed_by IS NULL)),
    CHECK (removed_at IS NULL OR on_load)
);

-- A roll can be on only ONE active (open or loaded) loading list. Two phones, two trucks: one wins.
CREATE UNIQUE INDEX IF NOT EXISTS load_scans_roll_one_active_load
    ON dispatch_load_scans (roll_id)
    WHERE on_load AND load_active AND removed_at IS NULL;

-- ...and is counted once per list, also after the list is finalized or abandoned.
CREATE UNIQUE INDEX IF NOT EXISTS load_scans_roll_once_per_load
    ON dispatch_load_scans (load_id, roll_id)
    WHERE on_load AND removed_at IS NULL;

-- One live swap per held roll on a list.
CREATE UNIQUE INDEX IF NOT EXISTS load_scans_one_swap_per_held_roll
    ON dispatch_load_scans (load_id, swap_for_roll_id)
    WHERE swap_for_roll_id IS NOT NULL AND removed_at IS NULL;

-- Tally poll.
CREATE INDEX IF NOT EXISTS load_scans_load_idx
    ON dispatch_load_scans (load_id, id);


-- Why copy the list's status onto every scan? "One active list per roll" needs the status in
-- the same row as roll_id for a partial unique index, and an index can't look at another
-- table. Two triggers keep the copy exact:
--   * a scan can only be inserted while its list is 'open'. The trigger takes a FOR SHARE lock
--     on the list row, so it waits for a concurrent Finish/Finalize/abandon and then sees the
--     new status (the foreign-key check alone takes a weaker lock that would not wait);
--   * when a list leaves the active set (finalized or abandoned), all its scans get
--     load_active = false in the same transaction, which frees their rolls. A finished list
--     can never come back.
CREATE OR REPLACE FUNCTION load_scans_require_open_load() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
DECLARE
    st text;
BEGIN
    SELECT status INTO st FROM dispatch_loads WHERE id = NEW.load_id FOR SHARE;
    IF st IS DISTINCT FROM 'open' THEN
        RAISE EXCEPTION 'loading list % is not open for scanning (status %)', NEW.load_id, st
            USING ERRCODE = 'check_violation';
    END IF;
    NEW.load_active := true;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER load_scans_require_open_load
    BEFORE INSERT ON dispatch_load_scans
    FOR EACH ROW EXECUTE FUNCTION load_scans_require_open_load();

-- Allowed status moves of a list, and freeing its rolls when it is finalized or abandoned.
CREATE OR REPLACE FUNCTION dispatch_loads_status_sync() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
BEGIN
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    -- allowed: open -> loaded | finalized | abandoned, loaded -> finalized | abandoned
    IF NOT (OLD.status = 'open' OR (OLD.status = 'loaded' AND NEW.status IN ('finalized', 'abandoned'))) THEN
        RAISE EXCEPTION 'loading list % cannot go from % to %', OLD.load_no, OLD.status, NEW.status;
    END IF;
    IF NEW.status IN ('finalized', 'abandoned') THEN
        UPDATE dispatch_load_scans SET load_active = false WHERE load_id = NEW.id AND load_active;
    END IF;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER dispatch_loads_status_sync
    AFTER UPDATE OF status ON dispatch_loads
    FOR EACH ROW EXECUTE FUNCTION dispatch_loads_status_sync();
