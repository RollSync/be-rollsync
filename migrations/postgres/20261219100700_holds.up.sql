-- Holds (reservations): a header per customer and one line per held roll.

CREATE SEQUENCE IF NOT EXISTS hold_no_seq;

CREATE TABLE IF NOT EXISTS holds (
    id                   BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hold_no              TEXT         NOT NULL UNIQUE
                                      DEFAULT ('H-' || lpad(nextval('hold_no_seq')::text, 6, '0')),
    customer_id          BIGINT       NOT NULL REFERENCES customers (id),
    -- set by "Hold from offer"
    offer_id             BIGINT,
    status               TEXT         NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'closed')),
    -- NULL = no expiry (admin only)
    expires_at           TIMESTAMPTZ,
    target_dispatch_date DATE,
    notes                TEXT,
    client_request_id    UUID         UNIQUE,
    created_by           BIGINT       NOT NULL REFERENCES users (id),
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    closed_at            TIMESTAMPTZ,

    CHECK ((status = 'closed') = (closed_at IS NOT NULL)),
    -- a hold made from an offer is for that offer's customer
    FOREIGN KEY (offer_id, customer_id) REFERENCES offers (id, customer_id),
    -- target of dispatch_loads' "same customer" foreign key
    UNIQUE (id, customer_id)
);

-- Expiry job: active holds by when they end.
CREATE INDEX IF NOT EXISTS holds_active_expiry_idx
    ON holds (expires_at) WHERE status = 'active';

-- A customer's holds by status.
CREATE INDEX IF NOT EXISTS holds_customer_idx
    ON holds (customer_id, status);

-- "Hold from offer" pressed twice never makes two live holds.
CREATE UNIQUE INDEX IF NOT EXISTS holds_one_active_per_offer
    ON holds (offer_id) WHERE status = 'active' AND offer_id IS NOT NULL;


CREATE TABLE IF NOT EXISTS hold_items (
    hold_id        BIGINT       NOT NULL REFERENCES holds (id),
    roll_id        BIGINT       NOT NULL REFERENCES rolls (id),
    added_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- set when the roll leaves the hold
    released_at    TIMESTAMPTZ,
    -- swapped = another roll went in its place (swap confirmed);
    -- missing = the roll was marked missing (count approval, or swap "investigate")
    release_reason TEXT         CHECK (release_reason IN ('released', 'expired', 'dispatched', 'swapped', 'missing')),

    PRIMARY KEY (hold_id, roll_id),
    CHECK ((released_at IS NULL) = (release_reason IS NULL))
);

-- A roll can sit in at most ONE open hold. Two people holding the same roll at once: one wins.
CREATE UNIQUE INDEX IF NOT EXISTS hold_items_one_open_hold_per_roll
    ON hold_items (roll_id) WHERE released_at IS NULL;
