# Shared fixtures: a real Postgres (testcontainers), a freshly migrated
# database per test, the app, and HTTP clients with their own cookie jars.

import base64
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic_settings import SettingsConfigDict
from testcontainers.community.postgres import PostgresContainer

from app.core.config import Settings
from app.core.database import Database
from app.core.logs import getLogger
from app.main import createApp
from tests.support.accounts import DbProbe, SeededUser, UserSeed, signIn
from tests.support.database import cloneTemplate, createTemplate, dropDatabase

BASE_URL = "http://testserver"


# Settings that ignore any .env file on the developer's machine.
class IsolatedSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


@pytest.fixture(scope="session")
def postgresUrl() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as postgres:
        yield postgres.get_connection_url()


# The migrated template every test database is copied from.
@pytest.fixture(scope="session")
def migratedTemplate(postgresUrl: str) -> str:
    createTemplate(postgresUrl)
    return postgresUrl


# A fresh migrated database for this test, dropped afterwards.
@pytest.fixture
def databaseUrl(migratedTemplate: str) -> Iterator[str]:
    url = cloneTemplate(migratedTemplate)
    yield url
    dropDatabase(migratedTemplate, url)


# httpx only sends Secure cookies over https, so tests turn Secure off.
@pytest.fixture
def settings(databaseUrl: str, tmp_path: Path) -> Settings:
    return IsolatedSettings(
        env="test",
        logFormat="json",
        publicUrl=BASE_URL,
        databaseUrl=databaseUrl,
        sessionCookieSecure=False,
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
        mailer="fake",
        fileStore="local",
        localFilesDir=str(tmp_path / "files"),
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = createApp(settings)
    async with application.router.lifespan_context(application):
        yield application


ClientFactory = Callable[[], AsyncClient]


# New clients for the same app; each keeps its own cookies (one browser each).
@pytest.fixture
async def newClient(app: FastAPI) -> AsyncIterator[ClientFactory]:
    async with AsyncExitStack() as stack:

        def build() -> AsyncClient:
            http = AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL)
            stack.push_async_callback(http.aclose)
            return http

        yield build


@pytest.fixture
def client(newClient: ClientFactory) -> AsyncClient:
    return newClient()


@pytest.fixture
def db(settings: Settings) -> DbProbe:
    return DbProbe(settings.databaseUrl, settings.mfaEncryptionKey.get_secret_value())


# The app's own database pool, for tests that call services directly.
@pytest.fixture
async def database(settings: Settings) -> AsyncIterator[Database]:
    instance = Database(settings, getLogger("test.database"))
    yield instance
    await instance.dispose()


@pytest.fixture
async def admin(db: DbProbe) -> SeededUser:
    return await db.addUser(UserSeed(email="admin@example.com", role="admin", mfa=True))


@pytest.fixture
async def staff(db: DbProbe) -> SeededUser:
    return await db.addUser(UserSeed(email="staff@example.com", role="staff"))


@pytest.fixture
async def viewer(db: DbProbe) -> SeededUser:
    return await db.addUser(UserSeed(email="viewer@example.com", role="viewer"))


@pytest.fixture
async def adminClient(newClient: ClientFactory, admin: SeededUser) -> AsyncClient:
    http = newClient()
    await signIn(http, admin)
    return http


@pytest.fixture
async def staffClient(newClient: ClientFactory, staff: SeededUser) -> AsyncClient:
    http = newClient()
    await signIn(http, staff)
    return http


@pytest.fixture
async def viewerClient(newClient: ClientFactory, viewer: SeededUser) -> AsyncClient:
    http = newClient()
    await signIn(http, viewer)
    return http
