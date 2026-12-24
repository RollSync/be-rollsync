-- Removes the inward drafts and the original-file name and SHA-256 of inwards.
DROP INDEX IF EXISTS inwards_source_file_sha256_idx;
ALTER TABLE inwards
    DROP COLUMN IF EXISTS source_file_sha256,
    DROP COLUMN IF EXISTS source_file_name;
DROP TABLE IF EXISTS inward_draft_rows;
DROP TABLE IF EXISTS inward_drafts;
