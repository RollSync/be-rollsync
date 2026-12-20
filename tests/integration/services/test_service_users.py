# The last-admin guard can't be reached through the API by one request (the
# caller is always another active admin), only by a race; so it is tested here.

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.cli import buildUserService
from app.core.auth import Actor
from app.core.config import Settings
from app.core.database import Database
from app.core.errors.base import AppException
from app.core.errors.domain import ConflictError
from app.core.logs import getLogger
from app.schemas.schema_users import UserUpdateIn
from app.services.service_users import UserChange
from tests.support.accounts import DbProbe, UserSeed


@pytest.fixture
async def database(settings: Settings) -> AsyncIterator[Database]:
    instance = Database(settings, getLogger("test.database"))
    yield instance
    await instance.dispose()


async def demote(
    database: Database, settings: Settings, actorId: int | None, targetId: int
) -> None:
    async with database.sessionFactory() as session:
        service = buildUserService(session, settings)
        change = UserChange(userId=targetId, body=UserUpdateIn(role="staff"))
        await service.updateUser(Actor(userId=actorId, ip=None), change)


async def testTheOnlyActiveAdminCannotBeDemoted(
    database: Database, settings: Settings, db: DbProbe
) -> None:
    only = await db.addUser(UserSeed(email="only@example.com", role="admin"))
    await db.addUser(UserSeed(email="retired@example.com", role="admin", isActive=False))
    with pytest.raises(ConflictError):
        await demote(database, settings, None, only.id)


async def testTwoAdminsDemotingEachOtherAtOnceLeaveOneAdmin(
    database: Database, settings: Settings, db: DbProbe
) -> None:
    first = await db.addUser(UserSeed(email="first@example.com", role="admin"))
    second = await db.addUser(UserSeed(email="second@example.com", role="admin"))
    results = await asyncio.gather(
        demote(database, settings, first.id, second.id),
        demote(database, settings, second.id, first.id),
        return_exceptions=True,
    )
    failures = [result for result in results if isinstance(result, AppException)]
    assert len(failures) == 1 and isinstance(failures[0], ConflictError)
    assert await db.fetchval("SELECT count(*) FROM users WHERE role = 'admin' AND is_active") == 1
