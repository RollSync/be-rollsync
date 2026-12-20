# The connection pool of one process (the API or the worker), its start-up
# retry, and the one-transaction-per-action helper services use.

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.constants.const_db import (
    DB_APPLICATION_NAME,
    DB_PING_TIMEOUT_SECONDS,
    PG_CONNECT_MAX_ATTEMPTS,
    PG_CONNECT_RETRY_DELAY_SECONDS,
    TRANSACTION_OPEN_KEY,
)
from app.core.config import Settings
from app.core.logs import AppLogger

CONNECT_ERRORS = (DBAPIError, OSError, TimeoutError)


class Database:
    def __init__(self, settings: Settings, logger: AppLogger) -> None:
        self.logger = logger
        self.engine: AsyncEngine = create_async_engine(
            settings.databaseUrl,
            pool_size=settings.dbPoolSize,
            max_overflow=settings.dbMaxOverflow,
            pool_pre_ping=True,
            connect_args={
                "server_settings": {"application_name": DB_APPLICATION_NAME, "timezone": "UTC"}
            },
        )
        self.sessionFactory = async_sessionmaker(self.engine, expire_on_commit=False)

    # Wait for the database at start-up, retrying with growing gaps. Raises the
    # last connection error when every attempt failed.
    async def connectWithRetry(self) -> None:
        delay = PG_CONNECT_RETRY_DELAY_SECONDS
        for attempt in range(1, PG_CONNECT_MAX_ATTEMPTS + 1):
            try:
                await self.selectOne()
                self.logger.info("database connected", attempt=attempt)
                return
            except CONNECT_ERRORS as err:
                if attempt == PG_CONNECT_MAX_ATTEMPTS:
                    raise
                self.logger.warning(
                    "database not reachable, retrying",
                    attempt=attempt,
                    retryInSeconds=delay,
                    error=str(err),
                )
                await asyncio.sleep(delay)
                delay *= 2

    # Whether the database answers within the ping timeout.
    async def ping(self) -> bool:
        try:
            async with asyncio.timeout(DB_PING_TIMEOUT_SECONDS):
                await self.selectOne()
        except CONNECT_ERRORS as err:
            self.logger.warning("database ping failed", error=str(err))
            return False
        return True

    async def selectOne(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()


def getDatabase(request: Request) -> Database:
    database: Database = request.app.state.database
    return database


# FastAPI dependency: one session per request, closed afterwards.
async def getSession(request: Request) -> AsyncIterator[AsyncSession]:
    async with getDatabase(request).sessionFactory() as session:
        yield session


# One business action = one transaction: commit on success, roll back on any
# error. Services wrap each action in this; repositories never commit. A
# service called inside another's transaction joins it: only the outermost
# block commits, so the whole action stays all-or-nothing.
@asynccontextmanager
async def transaction(session: AsyncSession) -> AsyncIterator[AsyncSession]:
    if session.info.get(TRANSACTION_OPEN_KEY):
        yield session
        return
    session.info[TRANSACTION_OPEN_KEY] = True
    try:
        async with outermostTransaction(session):
            yield session
    finally:
        session.info.pop(TRANSACTION_OPEN_KEY, None)


# Begins (or adopts the already-begun) transaction and ends it: commit, or
# roll back when the block raised.
@asynccontextmanager
async def outermostTransaction(session: AsyncSession) -> AsyncIterator[None]:
    if not session.in_transaction():
        async with session.begin():
            yield
        return
    try:
        yield
    except BaseException:
        await session.rollback()
        raise
    await session.commit()
