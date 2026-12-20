import asyncpg

from app.core.logs import LogOptions, getLogger, initLogger
from app.core.migrator import REPO_ROOT, MigrationOptions, PostgresMigrator

EXPECTED_TABLES = 37
EXPECTED_VIEWS = 6
TRACKING_TABLES = 1


# A fresh database for the real migrations, so other tests' tables don't count.
async def createDatabase(postgresUrl: str, name: str) -> str:
    dsn = postgresUrl.replace("postgresql+asyncpg://", "postgresql://")
    admin = await asyncpg.connect(dsn)
    await admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
    await admin.execute(f'CREATE DATABASE "{name}"')
    await admin.close()
    return dsn.rsplit("/", 1)[0] + f"/{name}"


async def countObjects(dsn: str) -> tuple[int, int, int]:
    connection = await asyncpg.connect(dsn)
    tables = await connection.fetchval(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    )
    views = await connection.fetchval(
        "SELECT count(*) FROM information_schema.views WHERE table_schema = 'public'"
    )
    version = await connection.fetchval("SELECT version FROM schema_migrations WHERE NOT dirty")
    await connection.close()
    return int(tables), int(views), int(version)


async def testProjectMigrationsBuildTheWholeSchemaOnce(postgresUrl: str) -> None:
    dsn = await createDatabase(postgresUrl, "project_migrations")
    initLogger(LogOptions(serviceName="test", env="test", level="WARNING", jsonOutput=True))
    folder = REPO_ROOT / "migrations" / "postgres"
    migrator = PostgresMigrator(MigrationOptions(dsn=dsn, migrationsDir=folder), getLogger("test"))
    await migrator.run()
    await migrator.run()
    latest = max(item.version for item in migrator.discover())
    assert await countObjects(dsn) == (EXPECTED_TABLES + TRACKING_TABLES, EXPECTED_VIEWS, latest)
