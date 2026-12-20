# Each model's columns must be exactly its table's columns in the migrated
# database, so a renamed or forgotten column fails here and not in production.

import asyncpg
import pytest

from app.core.config import Settings
from app.models import Base
from tests.support.database import libpqUrl


async def databaseColumns(settings: Settings, table: str) -> set[str]:
    connection = await asyncpg.connect(libpqUrl(settings.databaseUrl))
    try:
        rows = await connection.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = $1",
            table,
        )
    finally:
        await connection.close()
    return {row["column_name"] for row in rows}


@pytest.mark.parametrize("table", sorted(Base.metadata.tables))
async def testModelColumnsMatchTheTable(settings: Settings, table: str) -> None:
    modelColumns = {column.name for column in Base.metadata.tables[table].columns}
    assert modelColumns == await databaseColumns(settings, table)
