# Applies the plain SQL migrations in migrations/postgres, golang-migrate style.
# Files are "<version>_<name>.up.sql" (with a matching .down.sql), applied in
# version order. Progress is a single row in schema_migrations (version,
# dirty): a migration is marked dirty before it runs and clean after, so one
# that stopped halfway blocks every later run until it is fixed by hand. A
# session advisory lock keeps two runners from applying at once.

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path

import asyncpg

from app.constants.const_migrations import (
    MIGRATION_CLEAR_STATE_SQL,
    MIGRATION_CREATE_TRACKING_SQL,
    MIGRATION_LOCK_ID,
    MIGRATION_LOCK_POLL_SECONDS,
    MIGRATION_NO_TRANSACTION_MARKER,
    MIGRATION_READ_STATE_SQL,
    MIGRATION_STATEMENT_END_PATTERN,
    MIGRATION_UP_FILE_PATTERN,
    MIGRATION_WRITE_STATE_SQL,
    MIGRATIONS_DIR_PARTS,
)
from app.core.config import Settings
from app.core.errors.domain import MigrationDirty
from app.core.logs import AppLogger

ASYNCPG_SCHEME = "postgresql+asyncpg://"
LIBPQ_SCHEME = "postgresql://"
REPO_ROOT = Path(__file__).resolve().parents[2]


# Where the migrations are and which database to apply them to. Migrations
# run as the owner user (MIGRATION_DATABASE_URL), falling back to DATABASE_URL.
@dataclass(frozen=True)
class MigrationOptions:
    dsn: str
    migrationsDir: Path

    @classmethod
    def fromSettings(cls, settings: Settings) -> "MigrationOptions":
        url = settings.migrationDatabaseUrl or settings.databaseUrl
        return cls(
            dsn=url.replace(ASYNCPG_SCHEME, LIBPQ_SCHEME, 1),
            migrationsDir=REPO_ROOT.joinpath(*MIGRATIONS_DIR_PARTS),
        )


@dataclass(frozen=True)
class MigrationFile:
    version: int
    path: Path


# The tracking row: the latest version started, and whether it finished.
@dataclass(frozen=True)
class MigrationState:
    version: int
    dirty: bool


class PostgresMigrator:
    def __init__(self, options: MigrationOptions, logger: AppLogger) -> None:
        self.options = options
        self.logger = logger
        self.upFilePattern = re.compile(MIGRATION_UP_FILE_PATTERN)
        self.statementEndPattern = re.compile(MIGRATION_STATEMENT_END_PATTERN, re.MULTILINE)

    # Apply every pending migration under the advisory lock. Raises
    # MigrationDirty when an earlier run stopped halfway.
    async def run(self) -> None:
        if not self.options.migrationsDir.is_dir():
            self.logger.info(
                "no migrations directory, nothing to apply", path=str(self.options.migrationsDir)
            )
            return
        connection = await asyncpg.connect(self.options.dsn)
        try:
            await self.acquireLock(connection)
            await self.applyPending(connection)
        finally:
            await connection.close()

    # Wait for the advisory lock by polling, never by blocking: a runner
    # blocked inside a statement holds a snapshot, which a concurrent index
    # build by the lock holder would wait on forever. The lock is released when
    # the connection closes.
    async def acquireLock(self, connection: asyncpg.Connection) -> None:
        while not await connection.fetchval("SELECT pg_try_advisory_lock($1)", MIGRATION_LOCK_ID):
            self.logger.info("waiting for the migration lock")
            await asyncio.sleep(MIGRATION_LOCK_POLL_SECONDS)

    async def applyPending(self, connection: asyncpg.Connection) -> None:
        await self.ensureTrackingTable(connection)
        state = await self.readState(connection)
        if state is not None and state.dirty:
            raise MigrationDirty(
                f"database is dirty at migration {state.version}; fix it by hand before deploying"
            )
        pending = [
            item for item in self.discover() if state is None or item.version > state.version
        ]
        for item in pending:
            await self.apply(connection, item)
        self.logger.info(
            "migrations applied",
            applied=len(pending),
            version=pending[-1].version if pending else None,
        )

    # Every up-migration in the directory, oldest first.
    def discover(self) -> list[MigrationFile]:
        files = []
        for path in self.options.migrationsDir.iterdir():
            match = self.upFilePattern.match(path.name)
            if match:
                files.append(MigrationFile(version=int(match.group(1)), path=path))
        return sorted(files, key=lambda item: item.version)

    async def ensureTrackingTable(self, connection: asyncpg.Connection) -> None:
        await connection.execute(MIGRATION_CREATE_TRACKING_SQL)

    async def readState(self, connection: asyncpg.Connection) -> MigrationState | None:
        row = await connection.fetchrow(MIGRATION_READ_STATE_SQL)
        if row is None:
            return None
        return MigrationState(version=int(row["version"]), dirty=bool(row["dirty"]))

    # Replace the single tracking row.
    async def writeState(self, connection: asyncpg.Connection, state: MigrationState) -> None:
        async with connection.transaction():
            await connection.execute(MIGRATION_CLEAR_STATE_SQL)
            await connection.execute(MIGRATION_WRITE_STATE_SQL, state.version, state.dirty)

    # Mark the version dirty, run the file, then mark it clean. The dirty mark
    # is committed first, so a run that dies midway leaves it dirty.
    async def apply(self, connection: asyncpg.Connection, item: MigrationFile) -> None:
        self.logger.info("applying migration", file=item.path.name)
        await self.writeState(connection, MigrationState(version=item.version, dirty=True))
        sql = item.path.read_text()
        if sql.lstrip().startswith(MIGRATION_NO_TRANSACTION_MARKER):
            await self.executeWithoutTransaction(connection, sql)
        else:
            await self.executeInTransaction(connection, sql)
        await self.writeState(connection, MigrationState(version=item.version, dirty=False))

    async def executeInTransaction(self, connection: asyncpg.Connection, sql: str) -> None:
        if not sql.strip():
            return
        async with connection.transaction():
            await connection.execute(sql)

    # Run each statement on its own, in autocommit: CREATE INDEX CONCURRENTLY
    # refuses a transaction block. Session settings the file changed are reset
    # so they don't reach the next migration.
    async def executeWithoutTransaction(self, connection: asyncpg.Connection, sql: str) -> None:
        for statement in self.splitStatements(sql):
            await connection.execute(statement)
        await connection.execute("RESET ALL")

    # The statements of a no-transaction file, without comment-only chunks.
    def splitStatements(self, sql: str) -> list[str]:
        chunks = self.statementEndPattern.split(sql)
        return [chunk.strip() for chunk in chunks if self.hasStatement(chunk)]

    def hasStatement(self, chunk: str) -> bool:
        lines = (line.strip() for line in chunk.splitlines())
        return any(line and not line.startswith("--") for line in lines)
