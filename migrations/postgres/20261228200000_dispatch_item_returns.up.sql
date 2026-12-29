-- A roll taken back from a dispatch remembers when, so a dispatch cancelled
-- later still shows which rolls had already come back before the cancel
-- (is_cancelled alone covers both). Rolls returned before this migration are
-- marked from their return movement: on a completed dispatch every return was
-- a take-back; on a cancelled one, the cancel's returns share one transaction
-- time (the latest), so earlier returns were take-backs.

ALTER TABLE dispatch_items ADD COLUMN IF NOT EXISTS returned_at TIMESTAMPTZ;
ALTER TABLE dispatch_items DROP CONSTRAINT IF EXISTS dispatch_items_returned_check;
ALTER TABLE dispatch_items
    ADD CONSTRAINT dispatch_items_returned_check CHECK (returned_at IS NULL OR is_cancelled);

WITH returns AS (
    SELECT dispatch_id, roll_id, at,
        max(at) OVER (PARTITION BY dispatch_id) AS last_at
    FROM roll_movements
    WHERE type = 'return' AND dispatch_id IS NOT NULL
)
UPDATE dispatch_items AS item
SET returned_at = returns.at
FROM returns, dispatches AS dispatch
WHERE returns.dispatch_id = item.dispatch_id
    AND returns.roll_id = item.roll_id
    AND dispatch.id = item.dispatch_id
    AND item.is_cancelled
    AND item.returned_at IS NULL
    AND (dispatch.status = 'completed' OR returns.at < returns.last_at);
