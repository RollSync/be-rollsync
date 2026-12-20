-- Dispatches (invoice level): a header per invoice, one line per dispatched
-- roll, and the swaps an admin must resolve.

CREATE SEQUENCE IF NOT EXISTS dispatch_no_seq;

CREATE TABLE IF NOT EXISTS dispatches (
    id                BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispatch_no       TEXT         NOT NULL UNIQUE
                                   DEFAULT ('D-' || lpad(nextval('dispatch_no_seq')::text, 6, '0')),
    customer_id       BIGINT       NOT NULL REFERENCES customers (id),
    -- GST rule 46(b): up to 16 chars, letters/digits/'-'/'/', unique per financial year
    invoice_no        TEXT         NOT NULL CHECK (invoice_no ~ '^[A-Za-z0-9/-]{1,16}$'),
    dispatch_date     DATE         NOT NULL,
    -- Indian financial year (Apr-Mar): invoice numbers restart every year
    financial_year    SMALLINT     GENERATED ALWAYS AS (fin_year(dispatch_date)) STORED,
    transporter       TEXT,
    vehicle_no        TEXT,
    lr_no             TEXT,
    status            TEXT         NOT NULL DEFAULT 'completed' CHECK (status IN ('completed', 'cancelled')),
    -- the loading list it came from (NULL = desktop dispatch)
    load_id           BIGINT       UNIQUE,
    -- true while any swap is unresolved
    needs_review      BOOLEAN      NOT NULL DEFAULT FALSE,
    -- double-click / retry never dispatches twice
    client_request_id UUID         UNIQUE,
    created_by        BIGINT       NOT NULL REFERENCES users (id),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    cancelled_by      BIGINT       REFERENCES users (id),
    cancelled_at      TIMESTAMPTZ,
    cancel_reason     TEXT,

    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    -- a dispatch from a loading list is for that list's customer
    FOREIGN KEY (load_id, customer_id) REFERENCES dispatch_loads (id, customer_id),
    -- target of dispatch_swaps' "same list" foreign key
    UNIQUE (id, load_id)
);

-- The same invoice number cannot be used twice in one financial year.
CREATE UNIQUE INDEX IF NOT EXISTS dispatches_invoice_uq
    ON dispatches (lower(btrim(invoice_no)), financial_year)
    WHERE status = 'completed';

-- Dispatches by date, newest first.
CREATE INDEX IF NOT EXISTS dispatches_date_idx
    ON dispatches (dispatch_date DESC);

-- A customer's dispatches, newest first.
CREATE INDEX IF NOT EXISTS dispatches_customer_idx
    ON dispatches (customer_id, dispatch_date DESC);

-- Dispatches waiting for an admin to resolve a swap.
CREATE INDEX IF NOT EXISTS dispatches_needs_review_idx
    ON dispatches (created_at) WHERE needs_review;


CREATE TABLE IF NOT EXISTS dispatch_items (
    dispatch_id          BIGINT         NOT NULL REFERENCES dispatches (id),
    roll_id              BIGINT         NOT NULL REFERENCES rolls (id),
    dispatched_weight_kg NUMERIC(9, 2)  NOT NULL CHECK (dispatched_weight_kg > 0),
    -- NULL = sold straight from stock
    from_hold_id         BIGINT         REFERENCES holds (id),
    -- dispatch cancelled or roll returned
    is_cancelled         BOOLEAN        NOT NULL DEFAULT FALSE,

    PRIMARY KEY (dispatch_id, roll_id)
);

-- A roll can be dispatched only once (unless that dispatch line was cancelled).
CREATE UNIQUE INDEX IF NOT EXISTS dispatch_items_roll_once
    ON dispatch_items (roll_id) WHERE NOT is_cancelled;


-- An available roll of the same spec sent in place of a held one. The dispatch stays
-- "Needs review" until an admin resolves every swap. Two sources:
--   scan    = created at Finalize from the swap scans of a loading list (load_id, scan_id set)
--   desktop = the desktop Dispatch screen: the user classified an available roll as "swap for
--             held roll X" (load_id, scan_id NULL)
CREATE TABLE IF NOT EXISTS dispatch_swaps (
    id              BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispatch_id     BIGINT       NOT NULL REFERENCES dispatches (id),
    source          TEXT         NOT NULL CHECK (source IN ('scan', 'desktop')),
    load_id         BIGINT       REFERENCES dispatch_loads (id),
    scan_id         BIGINT       UNIQUE REFERENCES dispatch_load_scans (id),
    -- was on hold, not loaded
    held_roll_id    BIGINT       NOT NULL REFERENCES rolls (id),
    -- loaded instead (scanned or picked)
    scanned_roll_id BIGINT       NOT NULL,
    reason          TEXT         NOT NULL CHECK (reason IN ('not_reachable', 'damaged', 'other')),
    reason_note     TEXT,
    -- confirm     = the held roll goes back to available
    -- both_went   = the held roll was on the truck too and is added to the dispatch
    -- investigate = the held roll becomes 'missing' until found or written off
    resolution      TEXT         CHECK (resolution IN ('confirm', 'both_went', 'investigate')),
    resolution_note TEXT,
    resolved_by     BIGINT       REFERENCES users (id),
    resolved_at     TIMESTAMPTZ,
    -- who loaded or classified it
    created_by      BIGINT       NOT NULL REFERENCES users (id),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CHECK ((source = 'scan') = (load_id IS NOT NULL AND scan_id IS NOT NULL)),
    CHECK (source = 'scan' OR (load_id IS NULL AND scan_id IS NULL)),
    CHECK (held_roll_id <> scanned_roll_id),
    CHECK (reason <> 'other' OR reason_note IS NOT NULL),
    CHECK ((resolution IS NULL) = (resolved_at IS NULL) AND (resolution IS NULL) = (resolved_by IS NULL)),
    CHECK (resolved_at IS NULL OR resolved_at >= created_at),
    -- the dispatch came from this list (skipped for desktop rows: a foreign key with a NULL
    -- column is not checked, MATCH SIMPLE), and the swapped-in roll is on this dispatch
    FOREIGN KEY (dispatch_id, load_id)         REFERENCES dispatches (id, load_id),
    FOREIGN KEY (dispatch_id, scanned_roll_id) REFERENCES dispatch_items (dispatch_id, roll_id),
    UNIQUE (dispatch_id, held_roll_id),
    UNIQUE (dispatch_id, scanned_roll_id)
);

-- Swaps still waiting for an admin.
CREATE INDEX IF NOT EXISTS dispatch_swaps_open_idx
    ON dispatch_swaps (created_at) WHERE resolution IS NULL;
