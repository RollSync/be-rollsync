-- Removes the write-off reasons setting and the version of inwards.
DELETE FROM app_settings WHERE key = 'write_off_reasons';
ALTER TABLE inwards
    DROP COLUMN IF EXISTS version;
