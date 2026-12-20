import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.errors.domain import ConflictError
from app.core.errors.mapper import ErrorMapper


# A real unique violation from Postgres maps to CONFLICT (409).
async def testUniqueViolationBecomesConflict(postgresUrl: str) -> None:
    engine = create_async_engine(postgresUrl)
    async with engine.connect() as connection:
        await connection.execute(text("CREATE TEMP TABLE mapperProbe (code TEXT UNIQUE)"))
        await connection.execute(text("INSERT INTO mapperProbe VALUES ('a')"))
        with pytest.raises(DBAPIError) as caught:
            await connection.execute(text("INSERT INTO mapperProbe VALUES ('a')"))
    await engine.dispose()
    assert isinstance(ErrorMapper().toAppException(caught.value), ConflictError)
