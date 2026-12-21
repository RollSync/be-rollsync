# Test users written straight to the database, and signing them in through the API.

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pyotp
from httpx import AsyncClient

from app.core.security import hashPassword
from app.pkg.mfa.secret_box import AesGcmSecretBox
from tests.support.database import libpqUrl

DEFAULT_PASSWORD = "correct horse battery"
TOTP_STEP_SECONDS = 30


@dataclass(frozen=True)
class UserSeed:
    email: str
    role: str = "staff"
    password: str = DEFAULT_PASSWORD
    mfa: bool = False
    mustChangePassword: bool = False
    isActive: bool = True


@dataclass(frozen=True)
class SeededUser:
    id: int
    email: str
    password: str
    totpSecret: str | None


# The full name a seeded user gets: "staff@example.com" -> "Staff".
def nameFor(email: str) -> str:
    return email.split("@")[0].title()


def nameOf(user: SeededUser) -> str:
    return nameFor(user.email)


# Database access for tests, outside the app.
class DbProbe:
    def __init__(self, url: str, mfaKey: str) -> None:
        self.dsn = libpqUrl(url)
        self.box = AesGcmSecretBox(base64.b64decode(mfaKey))

    async def fetchval(self, sql: str, *args: Any) -> Any:
        connection = await asyncpg.connect(self.dsn)
        try:
            return await connection.fetchval(sql, *args)
        finally:
            await connection.close()

    async def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        connection = await asyncpg.connect(self.dsn)
        try:
            return list(await connection.fetch(sql, *args))
        finally:
            await connection.close()

    async def execute(self, sql: str, *args: Any) -> None:
        connection = await asyncpg.connect(self.dsn)
        try:
            await connection.execute(sql, *args)
        finally:
            await connection.close()

    async def addUser(self, seed: UserSeed) -> SeededUser:
        userId = await self.fetchval(
            "INSERT INTO users "
            "(email, full_name, role, password_hash, is_active, must_change_password) "
            "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
            seed.email,
            nameFor(seed.email),
            seed.role,
            hashPassword(seed.password),
            seed.isActive,
            seed.mustChangePassword,
        )
        secret = await self.enableMfa(userId) if seed.mfa else None
        return SeededUser(id=userId, email=seed.email, password=seed.password, totpSecret=secret)

    async def enableMfa(self, userId: int) -> str:
        secret = pyotp.random_base32()
        await self.execute(
            "INSERT INTO user_mfa (user_id, secret_encrypted, enabled_at) VALUES ($1, $2, now())",
            userId,
            self.box.seal(secret.encode()),
        )
        return secret

    # Move the session's last 2FA check into the past, so step-up is needed again.
    async def ageStepUp(self, minutes: int) -> None:
        await self.execute(
            "UPDATE sessions SET mfa_verified_at = mfa_verified_at - make_interval(mins => $1) "
            "WHERE mfa_verified_at IS NOT NULL",
            minutes,
        )


# A code for `stepsAhead` 30-second steps from now. Each code can be used once,
# so tests that need two codes in a row take the next step's code.
def totpCode(secret: str, stepsAhead: int = 0) -> str:
    moment = datetime.now(UTC) + timedelta(seconds=TOTP_STEP_SECONDS * stepsAhead)
    return pyotp.TOTP(secret).at(moment)


# Sign the user in on this client (with their 2FA code when they have one).
async def signIn(client: AsyncClient, user: SeededUser) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": user.password}
    )
    assert response.status_code == 200, response.text
    if user.totpSecret is not None:
        verified = await client.post(
            "/api/v1/auth/2fa/verify", json={"code": totpCode(user.totpSecret)}
        )
        assert verified.status_code == 200, verified.text
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    data: dict[str, Any] = me.json()["data"]
    return data
