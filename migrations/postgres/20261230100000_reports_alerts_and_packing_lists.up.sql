-- Step 9: the packing-list check keeps the uploaded file's name and the
-- weight basis of the list (its weights are net or gross, and the received
-- rolls are put on the same basis before comparing), and 2FA at sign-in
-- follows a setting.

-- the name the file was uploaded with, for the download
ALTER TABLE packing_lists ADD COLUMN IF NOT EXISTS source_file_name TEXT;
-- whether the list's weights are net or gross
ALTER TABLE packing_lists ADD COLUMN IF NOT EXISTS weight_basis TEXT NOT NULL DEFAULT 'net';
ALTER TABLE packing_lists DROP CONSTRAINT IF EXISTS packing_lists_weight_basis_check;
ALTER TABLE packing_lists
    ADD CONSTRAINT packing_lists_weight_basis_check CHECK (weight_basis IN ('net', 'gross'));

-- One confirmed list per inward at a time: a new upload cancels the earlier one.
CREATE UNIQUE INDEX IF NOT EXISTS packing_lists_inward_confirmed_uq
    ON packing_lists (inward_id) WHERE status = 'confirmed';

-- Who must use 2FA: off (nobody), optional (whoever turns it on), admins
-- (today's rule) or everyone.
INSERT INTO app_settings (key, value, description) VALUES
    ('mfa_mode', '"admins"', 'Who must use 2FA at sign-in: off, optional, admins or everyone')
ON CONFLICT (key) DO NOTHING;
