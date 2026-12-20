-- Month-end stock snapshots and low-stock levels per spec pattern.

-- Closing stock per spec and status at each month end (and so at each 31 March), written once
-- by the worker job snapshot_stock just after midnight IST on the 1st, from roll_status_as_of.
-- Movements are never back-dated after go-live (at = the time of the transaction), so a
-- snapshot never goes stale; the migration loads old history before the first snapshot.
CREATE TABLE IF NOT EXISTS stock_snapshots (
    id          BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- e.g. 2027-03-31 23:59:59.999999 IST
    period_end  TIMESTAMPTZ     NOT NULL,
    -- copies, not foreign keys: a snapshot never changes
    film        TEXT            NOT NULL,
    treatment   TEXT,
    micron      NUMERIC(5, 1)   NOT NULL,
    width_mm    NUMERIC(6, 1)   NOT NULL,
    status      TEXT            NOT NULL CHECK (status IN ('available', 'on_hold', 'missing')),
    rolls       INTEGER         NOT NULL CHECK (rolls > 0),
    mill_kg     NUMERIC(14, 2)  NOT NULL CHECK (mill_kg > 0),
    -- of the rolls that were weighed
    scale_kg    NUMERIC(14, 2),
    scale_rolls INTEGER         NOT NULL DEFAULT 0 CHECK (scale_rolls >= 0 AND scale_rolls <= rolls),
    created_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- One row per period, spec and status (NULLS NOT DISTINCT: no treatment equals no treatment).
CREATE UNIQUE INDEX IF NOT EXISTS stock_snapshots_uq
    ON stock_snapshots (period_end, film, treatment, micron, width_mm, status)
    NULLS NOT DISTINCT;


-- A minimum for a spec pattern (NULL = any), e.g. "BOPP Gloss, 20 micron, any width: 3,000 kg".
-- Measured on available stock only.
CREATE TABLE IF NOT EXISTS stock_levels (
    id         BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    film       TEXT            REFERENCES films (name) ON UPDATE CASCADE,
    treatment  TEXT            REFERENCES treatments (name) ON UPDATE CASCADE,
    micron     NUMERIC(5, 1)   CHECK (micron > 0 AND micron < 1000),
    width_mm   NUMERIC(6, 1)   CHECK (width_mm > 0),
    min_kg     NUMERIC(11, 2)  CHECK (min_kg > 0),
    min_rolls  INTEGER         CHECK (min_rolls > 0),
    -- DELETE /stock-levels sets this to false
    is_active  BOOLEAN         NOT NULL DEFAULT TRUE,
    notes      TEXT,
    created_by BIGINT          NOT NULL REFERENCES users (id),
    created_at TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    version    INTEGER         NOT NULL DEFAULT 1,

    CHECK (min_kg IS NOT NULL OR min_rolls IS NOT NULL)
);

-- One active level per spec pattern (NULLS NOT DISTINCT: "any width" equals "any width").
CREATE UNIQUE INDEX IF NOT EXISTS stock_levels_one_active_per_spec
    ON stock_levels (film, treatment, micron, width_mm)
    NULLS NOT DISTINCT WHERE is_active;
