-- Forgets how many rolls each closed loading list expected.
ALTER TABLE dispatch_loads DROP CONSTRAINT IF EXISTS dispatch_loads_expected_when_closed;
ALTER TABLE dispatch_loads DROP COLUMN IF EXISTS expected_rolls;
