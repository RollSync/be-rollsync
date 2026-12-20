-- The two append-only histories: roll movements (each roll's life story, and
-- stock at any past moment) and the audit log (who changed what).

-- One row every time a roll changes status, written in the SAME transaction.
-- Answers "what happened to roll X?" and "what was in stock on 31 March?".
-- (Field edits such as a new location go to audit_log, not here.)
--
-- Allowed moves (RollStateMachine in services/roll_state.py is the gatekeeper; the CHECK
-- below is the safety net):
--   inward        (new)               -> available
--   hold          available           -> on_hold
--   release       on_hold             -> available    (also swap "confirm")
--   expire        on_hold             -> available    (system)
--   dispatch      available | on_hold -> dispatched
--   return        dispatched          -> available    (admin)
--   write_off     available | missing -> written_off  (admin)
--   restore       written_off         -> available    (admin)
--   mark_missing  available | on_hold -> missing      (admin: count approval or swap "investigate";
--                                                     the open hold item is released in the same txn)
--   found         missing             -> available    (admin, or count approval)
CREATE TABLE IF NOT EXISTS roll_movements (
    id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- CASCADE: only a cancelled inward deletes rolls
    roll_id     BIGINT       NOT NULL REFERENCES rolls (id) ON DELETE CASCADE,
    at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    type        TEXT         NOT NULL CHECK (type IN ('inward', 'hold', 'release', 'expire', 'dispatch',
                                                      'return', 'write_off', 'restore', 'mark_missing', 'found')),
    from_status TEXT         CHECK (from_status IN ('available', 'on_hold', 'dispatched', 'written_off', 'missing')),
    to_status   TEXT         NOT NULL CHECK (to_status IN ('available', 'on_hold', 'dispatched', 'written_off', 'missing')),
    inward_id   BIGINT       REFERENCES inwards (id),
    hold_id     BIGINT       REFERENCES holds (id),
    dispatch_id BIGINT       REFERENCES dispatches (id),
    -- the count whose approval made this move
    count_id    BIGINT       REFERENCES stock_counts (id),
    -- NULL = system job (hold expiry)
    user_id     BIGINT       REFERENCES users (id),
    reason      TEXT,

    CHECK ((type = 'inward') = (from_status IS NULL)),
    -- each type starts and lands where the state machine says
    CHECK (CASE type
        WHEN 'inward'       THEN to_status = 'available'
        WHEN 'hold'         THEN from_status = 'available' AND to_status = 'on_hold'
        WHEN 'release'      THEN from_status = 'on_hold'   AND to_status = 'available'
        WHEN 'expire'       THEN from_status = 'on_hold'   AND to_status = 'available'
        WHEN 'dispatch'     THEN from_status IN ('available', 'on_hold') AND to_status = 'dispatched'
        WHEN 'return'       THEN from_status = 'dispatched' AND to_status = 'available'
        WHEN 'write_off'    THEN from_status IN ('available', 'missing') AND to_status = 'written_off'
        WHEN 'restore'      THEN from_status = 'written_off' AND to_status = 'available'
        WHEN 'mark_missing' THEN from_status IN ('available', 'on_hold') AND to_status = 'missing'
        WHEN 'found'        THEN from_status = 'missing'   AND to_status = 'available'
    END)
);

-- (roll_id, at DESC) serves a roll's history and roll_status_as_of (index scan + incremental
-- sort on id). Measured at 5M rolls / 18.8M movements: 565 MB and ~5 s for a whole-stock
-- as-of. A covering (roll_id, at DESC, id DESC) INCLUDE (to_status) index was ~2x faster but
-- 1-1.3 GB; month-end and year-end totals come from stock_snapshots, so the smaller one wins.
CREATE INDEX IF NOT EXISTS roll_movements_roll_idx
    ON roll_movements (roll_id, at DESC);

-- Movements in a period.
CREATE INDEX IF NOT EXISTS roll_movements_at_idx
    ON roll_movements (at);

-- The moves a count's approval made.
CREATE INDEX IF NOT EXISTS roll_movements_count_idx
    ON roll_movements (count_id) WHERE count_id IS NOT NULL;


-- Status of every roll at a past moment, e.g. closing stock on 31 March for the books.
-- 'missing' comes back as its own status: the roll is still ours (not written off) but
-- not sellable, so reports show it apart from available stock.
-- It reads the movement index up to that moment (about 20M rows at full size: ~5 s on one
-- core); month-end and year-end totals come from stock_snapshots instead, which is instant.
CREATE OR REPLACE FUNCTION roll_status_as_of(p_at TIMESTAMPTZ)
RETURNS TABLE (roll_id BIGINT, status TEXT)
LANGUAGE SQL STABLE AS $$
    SELECT DISTINCT ON (m.roll_id) m.roll_id, m.to_status
    FROM roll_movements m
    WHERE m.at <= p_at
    ORDER BY m.roll_id, m.at DESC, m.id DESC
$$;


-- Who changed what, written by the service layer (AuditService.record) in the same
-- transaction as the change. Append-only: the trigger below refuses updates and deletes.
CREATE TABLE IF NOT EXISTS audit_log (
    id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    -- NULL = system job (e.g. hold expiry)
    user_id     BIGINT       REFERENCES users (id),
    -- 'roll.edit', 'hold.create', 'swap.resolve', ...
    action      TEXT         NOT NULL,
    -- 'roll', 'hold', 'dispatch', 'offer', 'user', ...
    entity_type TEXT         NOT NULL,
    entity_id   BIGINT,
    -- human sentence shown in the UI
    summary     TEXT         NOT NULL,
    -- {"field": [old, new], ...}
    changes     JSONB,
    ip          INET
);

-- An entity's history, newest first.
CREATE INDEX IF NOT EXISTS audit_entity_idx
    ON audit_log (entity_type, entity_id, at DESC);

-- The whole log, newest first.
CREATE INDEX IF NOT EXISTS audit_at_idx
    ON audit_log (at DESC);

CREATE OR REPLACE FUNCTION forbid_audit_change() RETURNS TRIGGER LANGUAGE PLPGSQL AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;

CREATE OR REPLACE TRIGGER audit_log_append_only
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION forbid_audit_change();
