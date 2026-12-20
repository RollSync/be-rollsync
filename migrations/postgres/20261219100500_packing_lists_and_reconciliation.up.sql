-- Supplier packing lists, their lines, and the comparison of an inward with
-- its packing list(s) that an admin decides line by line.

CREATE SEQUENCE IF NOT EXISTS packing_list_no_seq;

-- The supplier's own list of what they sent. It can arrive before, with or after the inward,
-- so inward_id starts empty and is linked later. Parsed like an inward (Excel or AI OCR),
-- kept as a draft for review, then confirmed.
CREATE TABLE IF NOT EXISTS packing_lists (
    id                  BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    list_no             TEXT         NOT NULL UNIQUE
                                     DEFAULT ('PL-' || lpad(nextval('packing_list_no_seq')::text, 6, '0')),
    supplier_id         BIGINT       NOT NULL REFERENCES suppliers (id),
    -- the number printed on their list
    supplier_list_no    TEXT,
    -- helps match it to the right inward
    supplier_invoice_no TEXT,
    list_date           DATE,
    -- NULL until linked to its inward
    inward_id           BIGINT,
    -- per_spec = totals per spec only
    mode                TEXT         NOT NULL DEFAULT 'per_roll'
                                     CHECK (mode IN ('per_roll', 'per_spec')),
    source              TEXT         NOT NULL CHECK (source IN ('excel', 'ocr', 'manual')),
    -- original upload in file storage
    source_file_key     TEXT,
    -- model id, prompt version, raw AI output per page
    ocr_meta            JSONB,
    status              TEXT         NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed', 'cancelled')),
    notes               TEXT,
    client_request_id   UUID         UNIQUE,
    created_by          BIGINT       NOT NULL REFERENCES users (id),
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    confirmed_by        BIGINT       REFERENCES users (id),
    confirmed_at        TIMESTAMPTZ,
    cancelled_by        BIGINT       REFERENCES users (id),
    cancelled_at        TIMESTAMPTZ,
    cancel_reason       TEXT,
    version             INTEGER      NOT NULL DEFAULT 1,
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    -- the list must come from the same supplier as the inward it is linked to
    FOREIGN KEY (inward_id, supplier_id) REFERENCES inwards (id, supplier_id),
    CHECK ((confirmed_at IS NULL) = (confirmed_by IS NULL)),
    CHECK (status <> 'confirmed' OR confirmed_at IS NOT NULL),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
);

-- The same supplier list can't be uploaded twice (unless the first one was cancelled).
CREATE UNIQUE INDEX IF NOT EXISTS packing_lists_supplier_no_uq
    ON packing_lists (supplier_id, lower(btrim(supplier_list_no)))
    WHERE status <> 'cancelled' AND supplier_list_no IS NOT NULL;

-- The lists linked to an inward.
CREATE INDEX IF NOT EXISTS packing_lists_inward_idx
    ON packing_lists (inward_id) WHERE inward_id IS NOT NULL;

-- A supplier's lists, newest first.
CREATE INDEX IF NOT EXISTS packing_lists_supplier_idx
    ON packing_lists (supplier_id, created_at DESC);


-- One line of the supplier's list: one roll (per_roll) or one spec total (per_spec).
-- Spec fields may be empty while the list is a draft (an OCR line not mapped yet).
CREATE TABLE IF NOT EXISTS packing_list_lines (
    id                   BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    packing_list_id      BIGINT          NOT NULL REFERENCES packing_lists (id),
    line_no              INTEGER         NOT NULL CHECK (line_no > 0),
    -- as printed (per_roll lists)
    supplier_roll_no     TEXT,
    supplier_roll_no_key TEXT            GENERATED ALWAYS AS (roll_match_key(supplier_roll_no)) STORED,
    film                 TEXT            REFERENCES films (name) ON UPDATE CASCADE,
    treatment            TEXT            REFERENCES treatments (name) ON UPDATE CASCADE,
    micron               NUMERIC(5, 1)   CHECK (micron > 0 AND micron < 1000),
    width_mm             NUMERIC(6, 1)   CHECK (width_mm > 0),
    length_m             NUMERIC(9, 1)   CHECK (length_m > 0),
    -- > 1 only on per_spec lines
    roll_count           INTEGER         NOT NULL DEFAULT 1 CHECK (roll_count > 0),
    -- the roll's weight, or the spec's total
    weight_kg            NUMERIC(11, 2)  CHECK (weight_kg > 0),
    weight_basis         TEXT            CHECK (weight_basis IN ('net', 'gross')),
    -- OCR could not read part of the line
    illegible            BOOLEAN         NOT NULL DEFAULT FALSE,
    -- the line exactly as parsed
    raw                  JSONB,

    UNIQUE (packing_list_id, line_no)
);

-- A supplier roll number appears once per list.
CREATE UNIQUE INDEX IF NOT EXISTS packing_list_lines_roll_uq
    ON packing_list_lines (packing_list_id, supplier_roll_no_key)
    WHERE supplier_roll_no_key IS NOT NULL;


-- The result of comparing an inward with its packing list(s): one row per roll (level = roll),
-- or per spec (level = spec, for lists with totals only). An admin decides every difference.
-- Re-running the comparison marks the old rows superseded instead of deleting them.
CREATE TABLE IF NOT EXISTS inward_recon_lines (
    id                     BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inward_id              BIGINT          NOT NULL REFERENCES inwards (id),
    level                  TEXT            NOT NULL CHECK (level IN ('roll', 'spec')),
    -- NULL = not on the list (extra)
    packing_list_line_id   BIGINT          REFERENCES packing_list_lines (id),
    -- NULL = not received (missing). CASCADE: only "cancel a mistaken inward" deletes rolls,
    -- and then these rows describe an inward that no longer counts.
    roll_id                BIGINT          REFERENCES rolls (id) ON DELETE CASCADE,
    result                 TEXT            NOT NULL CHECK (result IN ('matched', 'missing', 'extra',
                                                                      'weight_mismatch', 'spec_mismatch')),
    -- the spec group (level = spec)
    film                   TEXT,
    treatment              TEXT,
    micron                 NUMERIC(5, 1),
    width_mm               NUMERIC(6, 1),
    -- what the list said vs what arrived. received_kg is our scale weight when the roll was
    -- weighed, otherwise its mill weight; either way it is first put on the list's basis
    -- (net or gross, adding or removing the core weight) so like is compared with like.
    expected_rolls         INTEGER         CHECK (expected_rolls >= 0),
    received_rolls         INTEGER         CHECK (received_rolls >= 0),
    expected_kg            NUMERIC(11, 2)  CHECK (expected_kg >= 0),
    received_kg            NUMERIC(11, 2)  CHECK (received_kg >= 0),
    -- mixed = a spec total with some rolls weighed and some not
    received_weight_source TEXT            CHECK (received_weight_source IN ('scale', 'mill', 'mixed')),
    weight_diff_kg         NUMERIC(11, 2)  GENERATED ALWAYS AS (received_kg - expected_kg) STORED,
    weight_diff_pct        NUMERIC(7, 2)   GENERATED ALWAYS AS (
                               CASE WHEN expected_kg > 0
                                    THEN round((received_kg - expected_kg) * 100 / expected_kg, 2) END) STORED,
    -- the tolerance that was applied
    tolerance_pct          NUMERIC(4, 2),
    -- {"micron": [20, 25]}: list value vs received
    spec_diff              JSONB,
    decision               TEXT            CHECK (decision IN ('accept', 'claim', 'reject')),
    decided_by             BIGINT          REFERENCES users (id),
    decided_at             TIMESTAMPTZ,
    note                   TEXT,
    created_at             TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    -- set when the comparison is re-run
    superseded_at          TIMESTAMPTZ,

    -- which side must be present for each result
    CHECK (level <> 'roll' OR CASE result
        WHEN 'missing' THEN packing_list_line_id IS NOT NULL AND roll_id IS NULL
        WHEN 'extra'   THEN packing_list_line_id IS NULL AND roll_id IS NOT NULL
        ELSE                packing_list_line_id IS NOT NULL AND roll_id IS NOT NULL END),
    CHECK (level <> 'spec' OR (roll_id IS NULL AND film IS NOT NULL
                               AND expected_rolls IS NOT NULL AND received_rolls IS NOT NULL)),
    CHECK (result <> 'spec_mismatch' OR level = 'roll'),
    -- nothing to decide on a match; a decision always says who and when
    CHECK (result <> 'matched' OR decision IS NULL),
    CHECK ((decision IS NULL) = (decided_at IS NULL) AND (decision IS NULL) = (decided_by IS NULL)),
    -- reject = write the received roll off, so there must be a roll
    CHECK (decision <> 'reject' OR roll_id IS NOT NULL),
    CHECK (received_weight_source IS NULL OR received_kg IS NOT NULL),
    CHECK (received_weight_source <> 'mixed' OR level = 'spec')
);

-- The current comparison of an inward, by result.
CREATE INDEX IF NOT EXISTS inward_recon_lines_inward_idx
    ON inward_recon_lines (inward_id, result) WHERE superseded_at IS NULL;

-- In the current comparison each list line and each roll appears once.
CREATE UNIQUE INDEX IF NOT EXISTS inward_recon_lines_pl_line_uq
    ON inward_recon_lines (packing_list_line_id)
    WHERE superseded_at IS NULL AND packing_list_line_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS inward_recon_lines_roll_uq
    ON inward_recon_lines (roll_id)
    WHERE superseded_at IS NULL AND roll_id IS NOT NULL;
