-- A finalized or abandoned loading list remembers how many rolls it expected
-- when it closed (its hold's rolls change afterwards, so the number can't be
-- worked out again). NULL while the list is active, and on lists closed
-- before this column.
ALTER TABLE dispatch_loads ADD COLUMN IF NOT EXISTS expected_rolls INTEGER
    CHECK (expected_rolls >= 0);
ALTER TABLE dispatch_loads ADD CONSTRAINT dispatch_loads_expected_when_closed
    CHECK (expected_rolls IS NULL OR status IN ('finalized', 'abandoned'));
