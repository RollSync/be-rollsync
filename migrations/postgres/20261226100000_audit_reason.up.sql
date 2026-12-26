-- Why a change was made, when the person had to say (editing a closed roll,
-- writing a roll off or restoring it, cancelling an inward), kept apart from
-- the summary so screens can show it on its own.

ALTER TABLE audit_log
    ADD COLUMN IF NOT EXISTS reason TEXT;
