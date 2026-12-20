-- Master data: customers, suppliers, and the film and treatment lookup lists.

CREATE TABLE IF NOT EXISTS customers (
    id             BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name           TEXT         NOT NULL,
    gstin          TEXT         CHECK (gstin ~ '^[0-9A-Z]{15}$'),
    contact_person TEXT,
    phone          TEXT,
    -- where offers are emailed
    email          TEXT,
    city           TEXT,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- "Colour flex", "COLOUR FLEX " and "colour flex" are the same customer.
CREATE UNIQUE INDEX IF NOT EXISTS customers_name_uq
    ON customers (lower(btrim(name)));


CREATE TABLE IF NOT EXISTS suppliers (
    id         BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       TEXT         NOT NULL,
    gstin      TEXT         CHECK (gstin ~ '^[0-9A-Z]{15}$'),
    is_active  BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Same supplier name, ignoring case and outer spaces, is the same supplier.
CREATE UNIQUE INDEX IF NOT EXISTS suppliers_name_uq
    ON suppliers (lower(btrim(name)));


-- Small lookup lists with natural keys, so a roll row reads "PET", not "film_id = 3".
-- Names are never blank: '' is the "any" sentinel in the price rule (spec_prices).
CREATE TABLE IF NOT EXISTS films (
    -- e.g. 'PET', 'BOPP Gloss', 'BP-TT'
    name                  TEXT          PRIMARY KEY CHECK (btrim(name) <> ''),
    -- for the optional weight cross-check
    density_g_cm3         NUMERIC(4, 3) CHECK (density_g_cm3 > 0),
    -- NULL = use the setting packing_weight_tolerance_pct
    packing_tolerance_pct NUMERIC(4, 2) CHECK (packing_tolerance_pct >= 0 AND packing_tolerance_pct < 100),
    is_active             BOOLEAN       NOT NULL DEFAULT TRUE
);


CREATE TABLE IF NOT EXISTS treatments (
    -- e.g. 'Corona Inside', 'Plain (Non-Treated)'
    name      TEXT     PRIMARY KEY CHECK (btrim(name) <> ''),
    is_active BOOLEAN  NOT NULL DEFAULT TRUE
);
