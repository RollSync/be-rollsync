-- Forgets when rolls were taken back from a dispatch.
ALTER TABLE dispatch_items DROP CONSTRAINT IF EXISTS dispatch_items_returned_check;
ALTER TABLE dispatch_items DROP COLUMN IF EXISTS returned_at;
