-- Dispatch and offers: a hold can close because its rolls were dispatched, an
-- offer remembers how it was sent, each offer line keeps the price
-- list's rate when someone typed a different one, and the letterhead printed on
-- offers is kept in settings (empty until the business fills it in; an offer
-- can't be issued without the company name and GSTIN).

ALTER TABLE holds DROP CONSTRAINT IF EXISTS holds_close_reason_check;
ALTER TABLE holds
    ADD CONSTRAINT holds_close_reason_check
    CHECK (close_reason IN ('released', 'expired', 'dispatched'));

-- how the offer last went to the customer (emailed by RollSync, or the image
-- shared on WhatsApp by hand) and the address it was emailed to
ALTER TABLE offers
    ADD COLUMN IF NOT EXISTS sent_via TEXT CHECK (sent_via IN ('email', 'whatsapp')),
    ADD COLUMN IF NOT EXISTS sent_to TEXT;
ALTER TABLE offers DROP CONSTRAINT IF EXISTS offers_sent_via_sent_at_check;
ALTER TABLE offers
    ADD CONSTRAINT offers_sent_via_sent_at_check CHECK ((sent_via IS NULL) = (sent_at IS NULL));
ALTER TABLE offers DROP CONSTRAINT IF EXISTS offers_sent_to_email_check;
ALTER TABLE offers
    ADD CONSTRAINT offers_sent_to_email_check CHECK (sent_to IS NULL OR sent_via = 'email');

-- the price list's rate for the roll when the line was priced (NULL = no price
-- applied); differs from rate_per_kg when someone typed the rate
ALTER TABLE offer_items
    ADD COLUMN IF NOT EXISTS list_rate NUMERIC(10, 2) CHECK (list_rate > 0);

INSERT INTO app_settings (key, value, description) VALUES
    ('company_name', '""', 'Company name printed at the top of every offer'),
    ('company_address', '""', 'Company address printed under the name on offers'),
    ('company_gstin', '""', 'Company GSTIN printed on offers'),
    ('company_phone', '""', 'Phone number printed on offers'),
    ('company_email', '""', 'Email address printed on offers for questions'),
    ('company_bank_details', '""', 'Bank details printed at the bottom of offers'),
    ('offer_signatory', '""', 'Name printed above "Authorised signatory" on offers')
ON CONFLICT (key) DO NOTHING;
