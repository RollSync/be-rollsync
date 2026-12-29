-- Removes the letterhead settings, the offer line's list rate, how the offer
-- was sent and the dispatched close reason.
DELETE FROM app_settings WHERE key IN ('company_name', 'company_address', 'company_gstin',
    'company_phone', 'company_email', 'company_bank_details', 'offer_signatory');
ALTER TABLE offer_items DROP COLUMN IF EXISTS list_rate;
ALTER TABLE offers
    DROP CONSTRAINT IF EXISTS offers_sent_to_email_check,
    DROP CONSTRAINT IF EXISTS offers_sent_via_sent_at_check,
    DROP COLUMN IF EXISTS sent_to,
    DROP COLUMN IF EXISTS sent_via;
ALTER TABLE holds DROP CONSTRAINT IF EXISTS holds_close_reason_check;
ALTER TABLE holds
    ADD CONSTRAINT holds_close_reason_check CHECK (close_reason IN ('released', 'expired'));
