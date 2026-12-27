-- Editing stock after it is received: a version on inwards (so two people
-- changing the same delivery's details can't overwrite each other), and the
-- reasons an admin picks from when writing a roll off.

ALTER TABLE inwards
    -- bumped on every change of the delivery's details; an edit sends the one it read
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;

INSERT INTO app_settings (key, value, description) VALUES
    ('write_off_reasons', '["Damaged", "Lost", "Sample", "Returned to supplier", "Other"]',
     'Reasons to choose from when writing a roll off ("Other" needs a note)')
ON CONFLICT (key) DO NOTHING;
