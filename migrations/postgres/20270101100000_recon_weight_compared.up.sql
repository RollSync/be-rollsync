-- Whether a packing-list line's weights could be compared. They can't when the
-- list and the roll are on different bases (net and gross) and the roll has no
-- core weight to add or take off: the line is then not flagged for weight.
ALTER TABLE inward_recon_lines ADD COLUMN IF NOT EXISTS weight_compared BOOLEAN NOT NULL DEFAULT TRUE;
