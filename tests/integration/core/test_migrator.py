from pathlib import Path

import asyncpg
import pytest

from app.core.errors.domain import MigrationDirty
from app.core.logs import LogOptions, getLogger, initLogger
from app.core.migrator import MigrationOptions, PostgresMigrator

FIRST = "CREATE TABLE IF NOT EXISTS migrator_probe (id BIGINT PRIMARY KEY);\n"
SECOND = "ALTER TABLE migrator_probe ADD COLUMN note TEXT;\n"
CONCURRENT = (
    "-- migrate:no-transaction\n"
    "CREATE INDEX CONCURRENTLY IF NOT EXISTS migrator_probe_note_idx ON migrator_probe (note);\n"
)


# A migrator over a fresh database and a temporary migrations folder.
@pytest.fixture
async def migrationSetup(postgresUrl: str, tmp_path: Path) -> tuple[PostgresMigrator, str]:
    dsn = postgresUrl.replace("postgresql+asyncpg://", "postgresql://")
    admin = await asyncpg.connect(dsn)
    await admin.execute("DROP DATABASE IF EXISTS migrator_test")
    await admin.execute("CREATE DATABASE migrator_test")
    await admin.close()
    testDsn = dsn.rsplit("/", 1)[0] + "/migrator_test"
    initLogger(LogOptions(serviceName="test", env="test", level="INFO", jsonOutput=True))
    migrator = PostgresMigrator(
        MigrationOptions(dsn=testDsn, migrationsDir=tmp_path), getLogger("test")
    )
    return migrator, testDsn


def writeMigration(folder: Path, name: str, sql: str) -> None:
    (folder / f"{name}.up.sql").write_text(sql)
    (folder / f"{name}.down.sql").write_text("")


async def readTracking(dsn: str) -> tuple[int, bool]:
    connection = await asyncpg.connect(dsn)
    row = await connection.fetchrow("SELECT version, dirty FROM schema_migrations")
    await connection.close()
    return int(row["version"]), bool(row["dirty"])


async def testAppliesPendingFilesInOrderOnlyOnce(
    migrationSetup: tuple[PostgresMigrator, str],
) -> None:
    migrator, dsn = migrationSetup
    folder = migrator.options.migrationsDir
    writeMigration(folder, "20261219100100_note", SECOND)
    writeMigration(folder, "20261219100000_probe", FIRST)
    await migrator.run()
    await migrator.run()
    assert await readTracking(dsn) == (20261219100100, False)


async def testRunsNoTransactionFilesStatementByStatement(
    migrationSetup: tuple[PostgresMigrator, str],
) -> None:
    migrator, dsn = migrationSetup
    folder = migrator.options.migrationsDir
    writeMigration(folder, "20261219100000_probe", FIRST + SECOND)
    writeMigration(folder, "20261219100100_index", CONCURRENT)
    await migrator.run()
    connection = await asyncpg.connect(dsn)
    exists = await connection.fetchval("SELECT to_regclass('migrator_probe_note_idx') IS NOT NULL")
    await connection.close()
    assert exists


async def testFailedFileLeavesDirtyAndBlocksLaterRuns(
    migrationSetup: tuple[PostgresMigrator, str],
) -> None:
    migrator, dsn = migrationSetup
    folder = migrator.options.migrationsDir
    writeMigration(folder, "20261219100000_broken", "CREATE TABLE broken (;\n")
    with pytest.raises(asyncpg.PostgresSyntaxError):
        await migrator.run()
    assert await readTracking(dsn) == (20261219100000, True)
    with pytest.raises(MigrationDirty):
        await migrator.run()
