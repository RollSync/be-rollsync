-- Receiving from a file: the uploaded file is read into a draft the user reviews and fixes
-- row by row, then Confirm turns the whole draft into one inward in a single transaction.
-- A draft is scratch: it is deleted at Confirm, on Discard, and by the staleDrafts clean-up job.

-- One uploaded delivery being reviewed. 'reading' while the file is being read (its file may
-- already be stored); 'ready' once every row is saved. A draft left 'reading' means the server
-- stopped mid-file: the clean-up deletes it and its file.
CREATE TABLE IF NOT EXISTS inward_drafts (
    id                    BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    status                TEXT         NOT NULL DEFAULT 'reading' CHECK (status IN ('reading', 'ready')),
    supplier_id           BIGINT       NOT NULL REFERENCES suppliers (id),
    supplier_invoice_no   TEXT         NOT NULL CHECK (btrim(supplier_invoice_no) <> ''),
    supplier_invoice_date DATE         NOT NULL,
    received_on           DATE         NOT NULL,
    -- what the mill weights on the list mean: film only (net) or film + core (gross)
    mill_weight_basis     TEXT         NOT NULL CHECK (mill_weight_basis IN ('net', 'gross')),
    -- the original file in file storage, its name on the user's computer, size and SHA-256
    source_file_key       TEXT         NOT NULL UNIQUE,
    source_file_name      TEXT         NOT NULL CHECK (btrim(source_file_name) <> ''),
    source_file_bytes     BIGINT       NOT NULL CHECK (source_file_bytes > 0),
    source_file_sha256    TEXT         NOT NULL CHECK (source_file_sha256 ~ '^[0-9a-f]{64}$'),
    created_by            BIGINT       NOT NULL REFERENCES users (id),
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- A user's open drafts, newest first.
CREATE INDEX IF NOT EXISTS inward_drafts_owner_idx
    ON inward_drafts (created_by, created_at DESC);

-- The clean-up: drafts by status and age.
CREATE INDEX IF NOT EXISTS inward_drafts_status_idx
    ON inward_drafts (status, updated_at);


-- One row of the uploaded file. Values are kept as text, exactly as the reader understood
-- them (numbers normalised, film and treatment as their master-list names), so a value that
-- isn't valid yet can still be shown and fixed. Confirm only runs when no row has a problem.
CREATE TABLE IF NOT EXISTS inward_draft_rows (
    draft_id         BIGINT   NOT NULL REFERENCES inward_drafts (id) ON DELETE CASCADE,
    -- the row number the user sees in Excel
    row_no           INTEGER  NOT NULL CHECK (row_no > 0),
    roll_no          TEXT,
    -- same rule as rolls.roll_no_key: case and spaces are ignored
    roll_no_key      TEXT     GENERATED ALWAYS AS (roll_code_key(roll_no)) STORED,
    film             TEXT,
    treatment        TEXT,
    micron           TEXT,
    width_mm         TEXT,
    length_m         TEXT,
    mill_weight_kg   TEXT,
    core_weight_kg   TEXT,
    scale_weight_kg  TEXT,
    supplier_roll_no TEXT,
    location_code    TEXT,
    remarks          TEXT,
    -- fields copied from the row above ("-" in the file), shown in grey
    filled           TEXT[]   NOT NULL DEFAULT '{}',
    -- [{"field": "micron", "message": "..."}]: problems block Confirm, warnings don't
    problems         JSONB    NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(problems) = 'array'),
    warnings         JSONB    NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(warnings) = 'array'),

    PRIMARY KEY (draft_id, row_no)
);

-- Roll numbers repeated within one draft.
CREATE INDEX IF NOT EXISTS inward_draft_rows_roll_no_idx
    ON inward_draft_rows (draft_id, roll_no_key);


-- The original file of a confirmed inward: its name (for the download) and SHA-256 (to warn
-- when the same file is received twice).
ALTER TABLE inwards
    ADD COLUMN IF NOT EXISTS source_file_name   TEXT CHECK (btrim(source_file_name) <> ''),
    ADD COLUMN IF NOT EXISTS source_file_sha256 TEXT CHECK (source_file_sha256 ~ '^[0-9a-f]{64}$');

CREATE INDEX IF NOT EXISTS inwards_source_file_sha256_idx
    ON inwards (source_file_sha256) WHERE source_file_sha256 IS NOT NULL;
