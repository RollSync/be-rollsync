# Shared fixtures: a real Postgres (testcontainers) and an HTTP client for the app.

import base64
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic_settings import SettingsConfigDict
from testcontainers.community.postgres import PostgresContainer

from app.core.config import Settings
from app.main import createApp

BASE_URL = "http://testserver"


# Settings that ignore any .env file on the developer's machine.
class IsolatedSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


@pytest.fixture(scope="session")
def postgresUrl() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as postgres:
        yield postgres.get_connection_url()


@pytest.fixture
def settings(postgresUrl: str, tmp_path: Path) -> Settings:
    return IsolatedSettings(
        env="test",
        logFormat="json",
        publicUrl=BASE_URL,
        databaseUrl=postgresUrl,
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
        mailer="fake",
        fileStore="local",
        localFilesDir=str(tmp_path / "files"),
    )


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = createApp(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as http,
    ):
        yield http
