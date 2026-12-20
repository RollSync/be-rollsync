# The SQL migration runner: its tracking table, its lock and its file rules.
# The tracking table has the same shape golang-migrate uses.

MIGRATIONS_DIR_PARTS = ("migrations", "postgres")
# The tracking table and the only SQL the runner runs against it, written out
# in full so no statement is built from strings at run time.
MIGRATION_CREATE_TRACKING_SQL = (
    "CREATE TABLE IF NOT EXISTS schema_migrations "
    "(version BIGINT NOT NULL PRIMARY KEY, dirty BOOLEAN NOT NULL)"
)
MIGRATION_READ_STATE_SQL = "SELECT version, dirty FROM schema_migrations LIMIT 1"
MIGRATION_CLEAR_STATE_SQL = "TRUNCATE schema_migrations"
MIGRATION_WRITE_STATE_SQL = "INSERT INTO schema_migrations (version, dirty) VALUES ($1, $2)"

# Fixed advisory-lock key, so two runners never apply migrations at once.
MIGRATION_LOCK_ID = 7_301_559_218
# Seconds a runner waits between tries while another runner holds the lock.
MIGRATION_LOCK_POLL_SECONDS = 2.0

# Matches "<version>_<name>.up.sql", e.g. "20261219100000_users.up.sql".
MIGRATION_UP_FILE_PATTERN = r"^(\d+)_.+\.up\.sql$"

# First-line marker of a migration that must run outside a transaction (for
# CREATE INDEX CONCURRENTLY). Such a file is split into statements at every
# line-ending ";", so it must not hold DO blocks or function bodies.
MIGRATION_NO_TRANSACTION_MARKER = "-- migrate:no-transaction"
MIGRATION_STATEMENT_END_PATTERN = r";[ \t]*$"
