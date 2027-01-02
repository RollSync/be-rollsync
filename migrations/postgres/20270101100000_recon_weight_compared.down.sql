-- Forgets whether each packing-list line's weights could be compared.
ALTER TABLE inward_recon_lines DROP COLUMN IF EXISTS weight_compared;
