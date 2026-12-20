# Database connection settings that are not per-environment, and the Postgres
# error codes the error mapper understands.

DB_APPLICATION_NAME = "rollsync"
DB_PING_TIMEOUT_SECONDS = 2.0

# Start-up connection retry: waits 3s, 6s, 12s, 24s (about 45s in all), so a
# database that is still starting after a power cut or restart doesn't
# crash-loop the API and worker; a longer outage still fails after the last try.
PG_CONNECT_MAX_ATTEMPTS = 5
PG_CONNECT_RETRY_DELAY_SECONDS = 3.0

# Predictable constraint names, so migrations and error messages can refer to them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Postgres SQLSTATE codes. A unique or exclusion violation means someone else
# saved the same thing first; the last three mean the write saved nothing and
# can simply be tried again.
PG_UNIQUE_VIOLATION = "23505"
PG_EXCLUSION_VIOLATION = "23P01"
PG_SERIALIZATION_FAILURE = "40001"
PG_DEADLOCK_DETECTED = "40P01"
PG_LOCK_NOT_AVAILABLE = "55P03"

# Marks an AsyncSession that is inside transaction(), so nested calls join it.
TRANSACTION_OPEN_KEY = "rollsyncTransactionOpen"
