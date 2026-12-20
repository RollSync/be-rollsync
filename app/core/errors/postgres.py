# Tells what kind of failure a Postgres error is, for the error mapper.

from sqlalchemy.exc import DBAPIError

from app.constants.const_db import (
    PG_DEADLOCK_DETECTED,
    PG_EXCLUSION_VIOLATION,
    PG_LOCK_NOT_AVAILABLE,
    PG_SERIALIZATION_FAILURE,
    PG_UNIQUE_VIOLATION,
)


class PostgresErrors:
    CONFLICT_STATES = frozenset({PG_UNIQUE_VIOLATION, PG_EXCLUSION_VIOLATION})
    RETRYABLE_STATES = frozenset(
        {PG_SERIALIZATION_FAILURE, PG_DEADLOCK_DETECTED, PG_LOCK_NOT_AVAILABLE}
    )

    # The SQLSTATE of the error the driver raised, or None when it has none.
    @classmethod
    def sqlState(cls, err: DBAPIError) -> str | None:
        state = getattr(err.orig, "sqlstate", None) or getattr(err.orig, "pgcode", None)
        return state if isinstance(state, str) else None

    # A unique or exclusion constraint refused the write: the same thing exists.
    @classmethod
    def isConflict(cls, err: DBAPIError) -> bool:
        return cls.sqlState(err) in cls.CONFLICT_STATES

    # The write lost a race (serialization, deadlock, lock timeout) and saved
    # nothing, so trying again is safe.
    @classmethod
    def isRetryable(cls, err: DBAPIError) -> bool:
        return cls.sqlState(err) in cls.RETRYABLE_STATES
