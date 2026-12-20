-- Receiving: inwards (one truck / supplier invoice) and the rolls they bring,
-- with the inward-number sequence and our own roll-number generator.

CREATE SEQUENCE IF NOT EXISTS inward_no_seq;

-- Our own roll numbers (setting roll_number_mode = 'own'): prefix + space + 6 digits, e.g.
-- 'RS 000123'. Called by the inward Confirm transaction for each roll, never by the client,
-- so two people confirming at once can't get the same number. A rolled-back Confirm leaves a
-- gap in the counter; that is harmless (the number is unique, not continuous).
CREATE SEQUENCE IF NOT EXISTS own_roll_no_seq;

CREATE OR REPLACE FUNCTION next_own_roll_no(p_prefix TEXT) RETURNS TEXT
LANGUAGE SQL VOLATILE AS $$
    SELECT btrim(p_prefix) || ' ' || lpad(nextval('own_roll_no_seq')::text, 6, '0')
$$;


-- One inward = one truck / supplier invoice received.
CREATE TABLE IF NOT EXISTS inwards (
    id                    BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inward_no             TEXT         NOT NULL UNIQUE
                                       DEFAULT ('IN-' || lpad(nextval('inward_no_seq')::text, 6, '0')),
    -- NULL only for migrated opening stock
    supplier_id           BIGINT       REFERENCES suppliers (id),
    supplier_invoice_no   TEXT,
    supplier_invoice_date DATE,
    received_on           DATE         NOT NULL,
    source                TEXT         NOT NULL CHECK (source IN ('excel', 'ocr', 'manual', 'migration')),
    -- original Excel/photo/PDF in file storage
    source_file_key       TEXT,
    -- model id, prompt version, raw AI output per page
    ocr_meta              JSONB,
    notes                 TEXT,
    status                TEXT         NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    -- packing-list reconciliation: none = no list compared yet, open = differences waiting
    -- for an admin ("Discrepancies open"), clear = every difference decided
    recon_status          TEXT         NOT NULL DEFAULT 'none' CHECK (recon_status IN ('none', 'open', 'clear')),
    -- makes "Confirm" safe to retry
    client_request_id     UUID         UNIQUE,
    created_by            BIGINT       NOT NULL REFERENCES users (id),
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    cancelled_by          BIGINT       REFERENCES users (id),
    cancelled_at          TIMESTAMPTZ,
    cancel_reason         TEXT,

    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    -- target of packing_lists' "same supplier" foreign key
    UNIQUE (id, supplier_id)
);

-- Inwards by receipt date, newest first.
CREATE INDEX IF NOT EXISTS inwards_received_on_idx
    ON inwards (received_on DESC);

-- A supplier's inwards by their invoice number.
CREATE INDEX IF NOT EXISTS inwards_supplier_invoice_idx
    ON inwards (supplier_id, supplier_invoice_no);

-- Inwards with reconciliation differences still open.
CREATE INDEX IF NOT EXISTS inwards_recon_open_idx
    ON inwards (received_on) WHERE recon_status = 'open';


-- One row per physical roll. `status` is the single answer to "where is this roll now?".
-- Roll numbers (setting roll_number_mode):
--   'mill' (default): roll_no IS the mill's printed number; mill_roll_no stays NULL.
--   'own':  roll_no is ours ('RS 000123', from next_own_roll_no() at Confirm) and the mill's
--           printed number, if the roll has one, is kept in mill_roll_no.
-- So the mill's number is always coalesce(mill_roll_no, roll_no) for rolls numbered 'mill'.
CREATE TABLE IF NOT EXISTS rolls (
    id                  BIGINT         GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    roll_no             TEXT           NOT NULL CHECK (btrim(roll_no) <> ''),
    -- 'S 44756', 's44756' and 'S44756 ' are treated as the same roll number
    roll_no_key         TEXT           GENERATED ALWAYS AS (roll_code_key(roll_no)) STORED,
    roll_no_source      TEXT           NOT NULL DEFAULT 'mill' CHECK (roll_no_source IN ('mill', 'own')),
    -- mill's number when roll_no is ours
    mill_roll_no        TEXT           CHECK (btrim(mill_roll_no) <> ''),
    inward_id           BIGINT         NOT NULL REFERENCES inwards (id),
    film                TEXT           NOT NULL REFERENCES films (name) ON UPDATE CASCADE,
    treatment           TEXT           REFERENCES treatments (name) ON UPDATE CASCADE,
    micron              NUMERIC(5, 1)  NOT NULL CHECK (micron > 0 AND micron < 1000),
    width_mm            NUMERIC(6, 1)  NOT NULL CHECK (width_mm > 0),
    length_m            NUMERIC(9, 1)  CHECK (length_m > 0),
    -- weight on the supplier list
    mill_weight_kg      NUMERIC(9, 2)  NOT NULL CHECK (mill_weight_kg > 0),
    -- does the mill report film only, or film + core?
    mill_weight_basis   TEXT           NOT NULL DEFAULT 'net'
                                       CHECK (mill_weight_basis IN ('net', 'gross')),
    -- lets us compare net with gross fairly
    core_weight_kg      NUMERIC(7, 2)  CHECK (core_weight_kg > 0),
    -- weighed in our warehouse (gross)
    scale_weight_kg     NUMERIC(9, 2)  CHECK (scale_weight_kg > 0),
    -- who weighed it, when, and where: at receipt (setting weigh_on_receipt) or at packing.
    -- Re-weighing at packing overwrites all four; audit_log keeps the old values.
    scale_weighed_at    TIMESTAMPTZ,
    scale_weighed_by    BIGINT         REFERENCES users (id),
    scale_weighed_stage TEXT           CHECK (scale_weighed_stage IN ('receipt', 'packing')),
    -- "Batch No."
    supplier_roll_no    TEXT,
    location_code       TEXT,
    remarks             TEXT,
    -- missing = not where it should be (a count, or a swap under investigation): not sellable,
    -- back to available when found, or written off
    status              TEXT           NOT NULL DEFAULT 'available'
                                       CHECK (status IN ('available', 'on_hold', 'dispatched', 'written_off', 'missing')),
    -- optimistic locking for edits
    version             INTEGER        NOT NULL DEFAULT 1,
    created_at          TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ    NOT NULL DEFAULT NOW(),

    -- a mill-numbered roll keeps its mill number in roll_no only
    CHECK (roll_no_source = 'own' OR mill_roll_no IS NULL),
    -- a scale weight always says who weighed it, when and at which stage (all four or none)
    CHECK ((scale_weight_kg IS NULL) = (scale_weighed_at IS NULL)
       AND (scale_weighed_at IS NULL) = (scale_weighed_by IS NULL)
       AND (scale_weighed_by IS NULL) = (scale_weighed_stage IS NULL))
);

-- No duplicate roll numbers, ever.
CREATE UNIQUE INDEX IF NOT EXISTS rolls_roll_no_uq
    ON rolls (roll_no_key);

-- List filters and stock by spec; INCLUDE lets "kg per spec" be read from the index alone.
CREATE INDEX IF NOT EXISTS rolls_spec_idx
    ON rolls (status, film, treatment, micron, width_mm) INCLUDE (mill_weight_kg);

-- The default list order (newest first) within a status, so page 1 never sorts 10 lakh rows.
CREATE INDEX IF NOT EXISTS rolls_status_created_idx
    ON rolls (status, created_at DESC, id DESC);

-- The rolls of one inward.
CREATE INDEX IF NOT EXISTS rolls_inward_idx
    ON rolls (inward_id);

-- Hourly integrity check: rolls changed lately.
CREATE INDEX IF NOT EXISTS rolls_updated_idx
    ON rolls (updated_at);

-- Fast "contains" search on roll numbers.
CREATE INDEX IF NOT EXISTS rolls_roll_no_trgm
    ON rolls USING gin (roll_no_key gin_trgm_ops);

-- Count scope by bay prefix.
CREATE INDEX IF NOT EXISTS rolls_location_idx
    ON rolls (location_code text_pattern_ops);

-- The mill's number (own mode): duplicate check at inward and look-up by a scanned mill barcode.
-- Not unique: the rule "unique per supplier" needs the supplier, which lives on inwards
-- (see system design 03 §5b).
CREATE INDEX IF NOT EXISTS rolls_mill_roll_no_idx
    ON rolls (roll_code_key(mill_roll_no)) WHERE mill_roll_no IS NOT NULL;

-- Packing-list matching (loose keys), per inward: the mill's number first, then the batch number.
CREATE INDEX IF NOT EXISTS rolls_match_mill_no_idx
    ON rolls (inward_id, roll_match_key(coalesce(mill_roll_no, roll_no)));

CREATE INDEX IF NOT EXISTS rolls_match_supplier_idx
    ON rolls (inward_id, roll_match_key(supplier_roll_no)) WHERE supplier_roll_no IS NOT NULL;
