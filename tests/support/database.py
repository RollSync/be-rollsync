# Test databases: one migrated template per run, and a fresh copy of it for
# every test (CREATE DATABASE … TEMPLATE takes a few tens of milliseconds).

import asyncio
import uuid

import asyncpg

from app.core.logs import LogOptions, getLogger, initLogger
from app.core.migrator import REPO_ROOT, MigrationOptions, PostgresMigrator

ASYNCPG_SCHEME = "postgresql+asyncpg://"
LIBPQ_SCHEME = "postgresql://"
TEMPLATE_NAME = "rollsync_template"


def libpqUrl(url: str) -> str:
    return url.replace(ASYNCPG_SCHEME, LIBPQ_SCHEME, 1)


def withDatabase(url: str, name: str) -> str:
    return url.rsplit("/", 1)[0] + f"/{name}"


async def runOnServer(serverUrl: str, statement: str) -> None:
    connection = await asyncpg.connect(libpqUrl(serverUrl))
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


# Build the template once: every real migration, applied to an empty database.
def createTemplate(serverUrl: str) -> None:
    async def build() -> None:
        await runOnServer(serverUrl, f'DROP DATABASE IF EXISTS "{TEMPLATE_NAME}" WITH (FORCE)')
        await runOnServer(serverUrl, f'CREATE DATABASE "{TEMPLATE_NAME}"')
        initLogger(LogOptions(serviceName="test", env="test", level="WARNING", jsonOutput=True))
        options = MigrationOptions(
            dsn=libpqUrl(withDatabase(serverUrl, TEMPLATE_NAME)),
            migrationsDir=REPO_ROOT / "migrations" / "postgres",
        )
        await PostgresMigrator(options, getLogger("test.migrate")).run()

    asyncio.run(build())


# A new database copied from the template; returns its asyncpg URL.
def cloneTemplate(serverUrl: str) -> str:
    name = f"t_{uuid.uuid4().hex[:12]}"
    asyncio.run(runOnServer(serverUrl, f'CREATE DATABASE "{name}" TEMPLATE "{TEMPLATE_NAME}"'))
    return withDatabase(serverUrl, name)


def dropDatabase(serverUrl: str, url: str) -> None:
    name = url.rsplit("/", 1)[1]
    asyncio.run(runOnServer(serverUrl, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
