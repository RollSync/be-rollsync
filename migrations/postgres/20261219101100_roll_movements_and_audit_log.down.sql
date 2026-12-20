-- Removes the audit log with its append-only guard, the as-of look-up and roll movements.
DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;
DROP FUNCTION IF EXISTS forbid_audit_change();
DROP TABLE IF EXISTS audit_log;
DROP FUNCTION IF EXISTS roll_status_as_of(TIMESTAMPTZ);
DROP TABLE IF EXISTS roll_movements;
