-- Holds and labels: a version on holds (so two people changing the same hold
-- can't overwrite each other), who last changed when a hold ends, why a closed
-- hold closed, and the label settings.

ALTER TABLE holds
    -- bumped on every change (rolls added or released, expiry, notes)
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1,
    -- set when an admin extends or shortens the hold after it was made
    ADD COLUMN IF NOT EXISTS expiry_changed_by BIGINT REFERENCES users (id),
    ADD COLUMN IF NOT EXISTS expiry_changed_at TIMESTAMPTZ,
    -- why a closed hold closed: every roll released by hand, or it expired
    ADD COLUMN IF NOT EXISTS close_reason TEXT CHECK (close_reason IN ('released', 'expired'));

-- A hold's releases and expiries, for its details.
CREATE INDEX IF NOT EXISTS roll_movements_hold_idx
    ON roll_movements (hold_id) WHERE hold_id IS NOT NULL;

INSERT INTO app_settings (key, value, description) VALUES
    ('label_sizes', '["100x50", "100x75", "75x50"]',
     'Label sizes offered when printing, width x height in mm (the first is the default)'),
    ('label_title', '"RollSync"', 'The title printed at the top of each roll label')
ON CONFLICT (key) DO NOTHING;
