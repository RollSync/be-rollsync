-- App settings: one JSONB value per key, seeded with every setting the app reads.

CREATE TABLE IF NOT EXISTS app_settings (
    key         TEXT         PRIMARY KEY,
    value       JSONB        NOT NULL,
    description TEXT         NOT NULL,
    updated_by  BIGINT       REFERENCES users (id),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- Default values. An admin changes them in the app; a re-run never overwrites them.
INSERT INTO app_settings (key, value, description) VALUES
    ('hold_default_days',            '2',     'Days a new hold lasts before it expires'),
    ('dispatch_variance_warn_pct',   '1.5',   'Warn when dispatch weight differs from mill weight by more than this %'),
    ('weight_check_tolerance_pct',   '3',     'Warn at inward when weight differs from micron x width x length x density'),
    ('ocr_enabled',                  'true',  'Allow reading photos / scanned PDFs with AI'),
    ('ocr_max_pages',                '20',    'Max pages per uploaded PDF'),
    ('packing_weight_tolerance_pct', '0.5',   'Packing list vs received weight: a bigger difference is a weight mismatch (a film can override it)'),
    ('offer_validity_days',          '7',     'Days an offer stays valid after it is issued'),
    ('offer_gst_pct',                '18',    'GST % printed on offers (prices are before GST)'),
    ('offer_terms',                  '"Prices are per kg, ex-warehouse, before GST. Subject to stock being available on confirmation. Payment as agreed."',
                                              'Terms printed on every offer (copied onto the offer)'),
    ('digest_time',                  '"08:00"', 'Time (IST) the daily digest email is sent'),
    ('digest_enabled',               'true',  'Send the daily digest at all'),
    ('quiet_hours',                  '"21:00-07:00"', 'Non-urgent emails wait until this window ends (IST)'),
    ('alert_hold_expiring_hours',    '6',     'Alert when an active hold ends within this many hours'),
    ('low_stock_recover_margin_pct', '10',    'A low-stock alert closes only when free stock is this % above the level'),
    ('mfa_step_up_minutes',          '15',    'A risky action needs a 2FA code entered within this many minutes'),
    ('scan_idle_minutes',            '30',    'A phone session used for scanning signs out after this many idle minutes'),
    ('load_abandon_hours',           '24',    'An OPEN loading list with no scan or edit for this long is abandoned by the worker'),
    ('dispatch_requires_scan',       'false', 'If true, dispatches can only be made by finalizing a scanned loading list'),
    ('email_from',                   '"RollSync <no-reply@example.com>"', 'Sender address for all emails (must be verified in SES)'),
    ('roll_number_mode',             '"mill"', 'mill = the mill''s printed number is our roll number; own = RollSync numbers each roll at Confirm'),
    ('roll_number_prefix',           '"RS"',  'Prefix of our own roll numbers (own mode): "RS" gives RS 000123'),
    ('weigh_on_receipt',             'false', 'If true, every roll needs a scale weight before an inward can be confirmed'),
    ('receipt_weight_warn_pct',      '1.5',   'Warn at receipt when the scale weight differs from the mill weight (same basis) by more than this %')
ON CONFLICT (key) DO NOTHING;
