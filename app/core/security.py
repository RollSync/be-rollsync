# Password hashing and session tokens (system design §11).

import asyncio
import hashlib
import secrets
from functools import lru_cache

import bcrypt

from app.constants.const_auth import (
    BCRYPT_MAX_BYTES,
    BCRYPT_ROUNDS,
    MIN_PASSWORD_LENGTH,
    SESSION_TOKEN_BYTES,
    TEMPORARY_PASSWORD_BYTES,
)
from app.core.errors.domain import ValidationError


# Raises ValidationError when a new password is too short or too long for bcrypt.
def checkPasswordRules(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode()) > BCRYPT_MAX_BYTES:
        raise ValidationError("Password is too long")


def hashPassword(password: str) -> str:
    checkPasswordRules(password)
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(BCRYPT_ROUNDS)).decode()


def verifyPassword(password: str, passwordHash: str) -> bool:
    encoded = password.encode()
    if len(encoded) > BCRYPT_MAX_BYTES:
        return False
    return bcrypt.checkpw(encoded, passwordHash.encode())


# The value that goes in the session cookie. Only its hash is stored.
def newSessionToken() -> str:
    return secrets.token_urlsafe(SESSION_TOKEN_BYTES)


# sessions.token_hash (bytea).
def hashToken(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


# A one-off password an admin hands to a user; the user must change it at first login.
def newTemporaryPassword() -> str:
    return secrets.token_urlsafe(TEMPORARY_PASSWORD_BYTES)


# A real bcrypt hash of a random password, checked when the email is unknown,
# so a wrong email takes as long as a wrong password.
@lru_cache(maxsize=1)
def dummyPasswordHash() -> str:
    return hashPassword(secrets.token_urlsafe(SESSION_TOKEN_BYTES))


# bcrypt takes a few hundred milliseconds on purpose; these run it on a worker
# thread so other requests keep moving meanwhile.
async def hashPasswordAsync(password: str) -> str:
    return await asyncio.to_thread(hashPassword, password)


async def verifyPasswordAsync(password: str, passwordHash: str) -> bool:
    return await asyncio.to_thread(verifyPassword, password, passwordHash)


async def dummyPasswordHashAsync() -> str:
    return await asyncio.to_thread(dummyPasswordHash)
