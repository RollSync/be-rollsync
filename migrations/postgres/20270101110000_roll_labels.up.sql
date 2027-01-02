-- The roll number on the roll's last printed label, and when it was printed.
-- A label matches the roll while label_roll_no = roll_no; after a renumber it
-- is out of date and needs printing again. NULL until a label is printed.
ALTER TABLE rolls ADD COLUMN IF NOT EXISTS label_roll_no TEXT;
ALTER TABLE rolls ADD COLUMN IF NOT EXISTS label_printed_at TIMESTAMPTZ;
ALTER TABLE rolls ADD CONSTRAINT rolls_label_printed_together
    CHECK ((label_roll_no IS NULL) = (label_printed_at IS NULL));
