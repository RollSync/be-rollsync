# Applies the SQL migrations in migrations/postgres. deploy.sh runs it as a
# one-off container before the new version starts.
# Run with: python -m app.migrate

import asyncio

from app.core.config import getSettings
from app.core.logs import LogOptions, getLogger, initLogger
from app.core.migrator import MigrationOptions, PostgresMigrator


async def main() -> None:
    settings = getSettings()
    initLogger(LogOptions.fromSettings(settings))
    migrator = PostgresMigrator(MigrationOptions.fromSettings(settings), getLogger("app.migrate"))
    await migrator.run()


if __name__ == "__main__":
    asyncio.run(main())
