-- Prices per spec pattern, the best-price look-up, and offers (priced quotations
-- of chosen rolls) with the triggers that freeze an issued offer.

-- Rupees per kg (before GST) for a spec pattern. NULL spec fields = "any", NULL customer =
-- everyone. A customer price beats a general one; a more specific spec beats a general one
-- (best_spec_price below). To change a rate, end the old row (valid_to) and add a new one.
CREATE TABLE IF NOT EXISTS spec_prices (
    id          BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id BIGINT          REFERENCES customers (id),
    film        TEXT            REFERENCES films (name) ON UPDATE CASCADE,
    treatment   TEXT            REFERENCES treatments (name) ON UPDATE CASCADE,
    micron      NUMERIC(5, 1)   CHECK (micron > 0 AND micron < 1000),
    width_mm    NUMERIC(6, 1)   CHECK (width_mm > 0),
    rate_per_kg NUMERIC(10, 2)  NOT NULL CHECK (rate_per_kg > 0),
    valid_from  DATE            NOT NULL,
    -- inclusive; NULL = until further notice
    valid_to    DATE,
    notes       TEXT,
    created_by  BIGINT          NOT NULL REFERENCES users (id),
    created_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    -- a price entered by mistake is retired, not deleted
    retired_by  BIGINT          REFERENCES users (id),
    retired_at  TIMESTAMPTZ,
    version     INTEGER         NOT NULL DEFAULT 1,

    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK ((retired_at IS NULL) = (retired_by IS NULL)),
    -- Two live prices for the same customer + spec pattern may not overlap in time.
    -- NULL means "any", and NULL = NULL is not true in SQL, so each nullable key is mapped
    -- to a sentinel a real value can never take (ids start at 1, micron and width are > 0,
    -- film and treatment names are never blank).
    CONSTRAINT spec_prices_no_overlap EXCLUDE USING gist (
        coalesce(customer_id, 0) WITH =,
        coalesce(film, '')       WITH =,
        coalesce(treatment, '')  WITH =,
        coalesce(micron, 0)      WITH =,
        coalesce(width_mm, 0)    WITH =,
        daterange(valid_from, valid_to, '[]') WITH &&
    ) WHERE (retired_at IS NULL)
);

-- A customer's live prices.
CREATE INDEX IF NOT EXISTS spec_prices_customer_idx
    ON spec_prices (customer_id) WHERE retired_at IS NULL;

-- Live prices by film and micron.
CREATE INDEX IF NOT EXISTS spec_prices_film_idx
    ON spec_prices (film, micron) WHERE retired_at IS NULL;


-- The price that applies to one roll spec for one customer on one day (or no row).
-- Customer-specific first, then the most specific pattern, then the newest.
CREATE OR REPLACE FUNCTION best_spec_price(p_customer_id BIGINT, p_film TEXT, p_treatment TEXT,
                                           p_micron NUMERIC, p_width_mm NUMERIC, p_on DATE)
RETURNS SETOF spec_prices
LANGUAGE SQL STABLE AS $$
    SELECT p.*
    FROM spec_prices p
    WHERE p.retired_at IS NULL
      AND daterange(p.valid_from, p.valid_to, '[]') @> p_on
      AND (p.customer_id IS NULL OR p.customer_id = p_customer_id)
      AND (p.film        IS NULL OR p.film        = p_film)
      AND (p.treatment   IS NULL OR p.treatment   = p_treatment)
      AND (p.micron      IS NULL OR p.micron      = p_micron)
      AND (p.width_mm    IS NULL OR p.width_mm    = p_width_mm)
    ORDER BY (p.customer_id IS NOT NULL) DESC,
             (p.film IS NOT NULL)::int + (p.treatment IS NOT NULL)::int
             + (p.micron IS NOT NULL)::int + (p.width_mm IS NOT NULL)::int DESC,
             p.valid_from DESC, p.id DESC
    LIMIT 1
$$;


-- Offer numbers: OF-<financial year>-<counter>, e.g. OF-2627-000018. Same mechanism as the
-- other document numbers (one sequence, number built inside the row), with the financial year
-- from fin_year(), exactly as dispatches.financial_year. The counter never repeats, so the
-- number is unique even though the counter does not restart each April.
CREATE SEQUENCE IF NOT EXISTS offer_no_seq;

-- A priced quotation of chosen available rolls. It never reserves stock. Once issued its
-- content is frozen (trigger below); a change means a new offer that replaces it.
CREATE TABLE IF NOT EXISTS offers (
    id                BIGINT          GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_seq         BIGINT          NOT NULL UNIQUE DEFAULT nextval('offer_no_seq'),
    offer_date        DATE            NOT NULL DEFAULT ist_today(),
    financial_year    SMALLINT        GENERATED ALWAYS AS (fin_year(offer_date)) STORED,
    offer_no          TEXT            GENERATED ALWAYS AS
                                      ('OF-' || fin_year_code(offer_date) || '-' || lpad(offer_seq::text, 6, '0')) STORED,
    customer_id       BIGINT          NOT NULL REFERENCES customers (id),
    status            TEXT            NOT NULL DEFAULT 'draft'
                                      CHECK (status IN ('draft', 'issued', 'sent', 'accepted', 'expired',
                                                        'cancelled', 'superseded')),
    valid_until       DATE            NOT NULL,
    -- copy of offer_gst_pct
    gst_pct           NUMERIC(4, 2)   NOT NULL CHECK (gst_pct >= 0 AND gst_pct <= 40),
    -- copy of offer_terms
    terms             TEXT            NOT NULL,
    total_rolls       INTEGER         NOT NULL DEFAULT 0 CHECK (total_rolls >= 0),
    total_kg          NUMERIC(12, 2)  NOT NULL DEFAULT 0 CHECK (total_kg >= 0),
    -- before GST
    subtotal          NUMERIC(14, 2)  NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
    gst_amount        NUMERIC(14, 2)  NOT NULL DEFAULT 0 CHECK (gst_amount >= 0),
    grand_total       NUMERIC(14, 2)  GENERATED ALWAYS AS (subtotal + gst_amount) STORED,
    -- the issued PDF in file storage
    pdf_key           TEXT,
    pdf_sha256        BYTEA           CHECK (octet_length(pdf_sha256) = 32),
    -- one PNG of the offer for WhatsApp (pages stacked, offers of up to 4 pages; longer
    -- offers are shared as the PDF only). Made at issue, frozen with the PDF.
    image_key         TEXT,
    image_sha256      BYTEA           CHECK (octet_length(image_sha256) = 32),
    -- the offer this one supersedes
    replaces_offer_id BIGINT          REFERENCES offers (id),
    notes             TEXT,
    client_request_id UUID            UNIQUE,
    created_by        BIGINT          NOT NULL REFERENCES users (id),
    created_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    issued_by         BIGINT          REFERENCES users (id),
    issued_at         TIMESTAMPTZ,
    -- last time it was emailed
    sent_at           TIMESTAMPTZ,
    accepted_at       TIMESTAMPTZ,
    cancelled_by      BIGINT          REFERENCES users (id),
    cancelled_at      TIMESTAMPTZ,
    cancel_reason     TEXT,
    version           INTEGER         NOT NULL DEFAULT 1,

    UNIQUE (offer_no),
    -- target of holds' "same customer" foreign key
    UNIQUE (id, customer_id),
    CHECK (valid_until >= offer_date),
    CHECK (issued_at IS NULL OR valid_until >= (issued_at AT TIME ZONE 'Asia/Kolkata')::DATE),
    CHECK (gst_amount = round(subtotal * gst_pct / 100, 2)),
    CHECK (replaces_offer_id <> id),
    -- every offer that left draft (other than a cancelled draft) has its frozen PDF
    CHECK (status IN ('draft', 'cancelled')
           OR (issued_at IS NOT NULL AND issued_by IS NOT NULL AND pdf_key IS NOT NULL AND pdf_sha256 IS NOT NULL)),
    CHECK (status <> 'draft' OR issued_at IS NULL),
    CHECK ((image_key IS NULL) = (image_sha256 IS NULL)),
    -- the image is made with the PDF
    CHECK (image_key IS NULL OR pdf_key IS NOT NULL),
    CHECK (status <> 'sent' OR sent_at IS NOT NULL),
    CHECK (status <> 'accepted' OR accepted_at IS NOT NULL),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
);

-- A customer's offers, newest first.
CREATE INDEX IF NOT EXISTS offers_customer_idx
    ON offers (customer_id, created_at DESC);

-- Expiry job: the live offers by their last valid day.
CREATE INDEX IF NOT EXISTS offers_live_idx
    ON offers (valid_until) WHERE status IN ('issued', 'sent');

-- An offer is replaced by at most one live offer.
CREATE UNIQUE INDEX IF NOT EXISTS offers_replaces_uq
    ON offers (replaces_offer_id)
    WHERE replaces_offer_id IS NOT NULL AND status <> 'cancelled';


-- One roll on an offer, with everything printed copied at that moment, so a later price
-- change, roll edit or film rename never rewrites an issued offer.
CREATE TABLE IF NOT EXISTS offer_items (
    offer_id    BIGINT          NOT NULL REFERENCES offers (id),
    roll_id     BIGINT          NOT NULL REFERENCES rolls (id),
    line_no     INTEGER         NOT NULL CHECK (line_no > 0),
    roll_no     TEXT            NOT NULL,
    film        TEXT            NOT NULL,
    treatment   TEXT,
    micron      NUMERIC(5, 1)   NOT NULL,
    width_mm    NUMERIC(6, 1)   NOT NULL,
    weight_kg   NUMERIC(9, 2)   NOT NULL CHECK (weight_kg > 0),
    rate_per_kg NUMERIC(10, 2)  NOT NULL CHECK (rate_per_kg > 0),
    amount      NUMERIC(12, 2)  NOT NULL,
    -- where the rate came from; NULL = typed by hand
    price_id    BIGINT          REFERENCES spec_prices (id),

    PRIMARY KEY (offer_id, roll_id),
    UNIQUE (offer_id, line_no),
    CHECK (amount = round(weight_kg * rate_per_kg, 2))
);

-- The offers a roll is on.
CREATE INDEX IF NOT EXISTS offer_items_roll_idx
    ON offer_items (roll_id);


-- An issued offer never changes (PDF and WhatsApp image included): only its status and the
-- sent/accepted/cancelled stamps may.
-- Its lines can't be added, changed or removed. Issuing checks the totals against the lines.
CREATE OR REPLACE FUNCTION offers_guard() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
DECLARE
    n integer; kg numeric; amt numeric;
BEGIN
    IF NEW.offer_seq <> OLD.offer_seq OR NEW.offer_date <> OLD.offer_date THEN
        RAISE EXCEPTION 'offer % number and date cannot change', OLD.offer_no;
    END IF;
    IF OLD.status <> 'draft' THEN
        IF NEW.status = 'draft' THEN
            RAISE EXCEPTION 'offer % cannot go back to draft', OLD.offer_no;
        END IF;
        IF (NEW.customer_id, NEW.valid_until, NEW.gst_pct, NEW.terms, NEW.total_rolls, NEW.total_kg,
            NEW.subtotal, NEW.gst_amount, NEW.pdf_key, NEW.pdf_sha256, NEW.image_key, NEW.image_sha256,
            NEW.issued_at, NEW.issued_by, NEW.replaces_offer_id)
           IS DISTINCT FROM
           (OLD.customer_id, OLD.valid_until, OLD.gst_pct, OLD.terms, OLD.total_rolls, OLD.total_kg,
            OLD.subtotal, OLD.gst_amount, OLD.pdf_key, OLD.pdf_sha256, OLD.image_key, OLD.image_sha256,
            OLD.issued_at, OLD.issued_by, OLD.replaces_offer_id) THEN
            RAISE EXCEPTION 'offer % is issued and cannot be edited; make a new offer that replaces it', OLD.offer_no;
        END IF;
    ELSIF NEW.status = 'issued' THEN
        SELECT count(*), coalesce(sum(weight_kg), 0), coalesce(sum(amount), 0)
          INTO n, kg, amt FROM offer_items WHERE offer_id = NEW.id;
        IF n = 0 OR n <> NEW.total_rolls OR kg <> NEW.total_kg OR amt <> NEW.subtotal THEN
            RAISE EXCEPTION 'offer % totals do not match its lines (or it has none)', OLD.offer_no;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER offers_guard
    BEFORE UPDATE ON offers
    FOR EACH ROW EXECUTE FUNCTION offers_guard();

-- The lines of an offer change only while it is a draft.
CREATE OR REPLACE FUNCTION offer_items_guard() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
DECLARE
    st text;
BEGIN
    SELECT status INTO st FROM offers
     WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.offer_id ELSE NEW.offer_id END
       FOR SHARE;                                   -- waits for a concurrent "issue"
    IF st IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'lines of an issued offer cannot change';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE OR REPLACE TRIGGER offer_items_guard
    BEFORE INSERT OR UPDATE OR DELETE ON offer_items
    FOR EACH ROW EXECUTE FUNCTION offer_items_guard();
