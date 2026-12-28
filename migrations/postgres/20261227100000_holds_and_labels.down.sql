-- Removes the label settings, the hold movements index and the hold columns added for Step 4.
DELETE FROM app_settings WHERE key IN ('label_sizes', 'label_title');
DROP INDEX IF EXISTS roll_movements_hold_idx;
ALTER TABLE holds
    DROP COLUMN IF EXISTS close_reason,
    DROP COLUMN IF EXISTS expiry_changed_at,
    DROP COLUMN IF EXISTS expiry_changed_by,
    DROP COLUMN IF EXISTS version;
