DELETE FROM app_settings WHERE key = 'mfa_mode';
DROP INDEX IF EXISTS packing_lists_inward_confirmed_uq;
ALTER TABLE packing_lists DROP CONSTRAINT IF EXISTS packing_lists_weight_basis_check;
ALTER TABLE packing_lists DROP COLUMN IF EXISTS weight_basis;
ALTER TABLE packing_lists DROP COLUMN IF EXISTS source_file_name;
