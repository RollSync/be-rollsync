-- Steps 7 + 8: a loading-list scan keeps the words its phone was shown (a
-- retried scan gets exactly the first answer back, names included), a count
-- remembers how many rolls it expected when it closed, and a recount
-- remembers the rolls it checks (its expected set is those rolls, not a bay
-- or a spec).

-- What the phone said for this scan ("Held for Metro Pouches (H-000219)").
ALTER TABLE dispatch_load_scans ADD COLUMN IF NOT EXISTS message TEXT NOT NULL DEFAULT '';

-- Rolls in stock the count covered when it closed (NULL while open or cancelled open).
ALTER TABLE stock_counts ADD COLUMN IF NOT EXISTS expected_rolls INTEGER
    CHECK (expected_rolls >= 0);
ALTER TABLE stock_counts ADD CONSTRAINT stock_counts_expected_at_close
    CHECK ((closed_at IS NULL) = (expected_rolls IS NULL));

-- The rolls a recount checks. CASCADE: only a cancelled inward deletes rolls.
CREATE TABLE IF NOT EXISTS stock_count_targets (
    count_id BIGINT NOT NULL REFERENCES stock_counts (id),
    roll_id  BIGINT NOT NULL REFERENCES rolls (id) ON DELETE CASCADE,

    PRIMARY KEY (count_id, roll_id)
);
