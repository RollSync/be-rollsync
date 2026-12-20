# Login sessions: starting one, checking a cookie on every request, rotating
# the token, counting wrong 2FA codes and ending sessions. Never opens a
# transaction itself: callers run these inside theirs.

import ipaddress
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.constants.const_auth import (
    LAST_SEEN_WRITE_SECONDS,
    MFA_MAX_FAILURES,
    MFA_PENDING_MINUTES,
    NEW_DEVICE_IPV4_PREFIX,
    NEW_DEVICE_IPV6_PREFIX,
    NEW_DEVICE_LOOKBACK_DAYS,
)
from app.constants.const_settings import SETTING_MFA_STEP_UP_MINUTES, SETTING_SCAN_IDLE_MINUTES
from app.core.auth import ClientInfo
from app.core.config import Settings
from app.core.security import hashToken, newSessionToken
from app.models.model_users import LoginSession
from app.pkg.utils.time import nowUtc
from app.repositories.repo_sessions import (
    DeviceQuery,
    SessionRepositoryInf,
    SessionWithUser,
    TokenRotation,
)
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class NewSession:
    userId: int
    mfaPending: bool
    client: ClientInfo


# The cookie token (shown to the browser once) and the session it opens.
@dataclass(frozen=True)
class IssuedSession:
    token: str
    sessionId: int


@dataclass(frozen=True)
class SessionServiceDependencies:
    sessions: SessionRepositoryInf
    settings: SettingsServiceInf
    config: Settings


class SessionServiceInf(ABC):
    @abstractmethod
    async def start(self, new: NewSession) -> IssuedSession: ...

    @abstractmethod
    async def resolve(self, token: str) -> SessionWithUser | None: ...

    @abstractmethod
    async def rotate(self, sessionId: int, mfaVerified: bool) -> str: ...

    @abstractmethod
    async def recordMfaFailure(self, sessionId: int) -> bool: ...

    @abstractmethod
    async def markStepUp(self, sessionId: int) -> None: ...

    @abstractmethod
    async def stepUpIsFresh(self, mfaVerifiedAt: datetime | None) -> bool: ...

    @abstractmethod
    async def listLive(self, userId: int) -> Sequence[LoginSession]: ...

    @abstractmethod
    async def end(self, sessionId: int) -> bool: ...

    @abstractmethod
    async def endOwn(self, userId: int, sessionId: int) -> bool: ...

    @abstractmethod
    async def endAll(self, userId: int, exceptSessionId: int | None) -> int: ...

    @abstractmethod
    async def isNewDevice(self, userId: int, sessionId: int, client: ClientInfo) -> bool: ...


class SessionService(SessionServiceInf):
    def __init__(self, dependencies: SessionServiceDependencies) -> None:
        self.sessions = dependencies.sessions
        self.settings = dependencies.settings
        self.config = dependencies.config

    # A new session with a fresh token. A 2FA user's session starts pending.
    async def start(self, new: NewSession) -> IssuedSession:
        token = newSessionToken()
        now = nowUtc()
        row = LoginSession(
            userId=new.userId,
            tokenHash=hashToken(token),
            mfaState="pending" if new.mfaPending else "none",
            lastSeenAt=now,
            expiresAt=now + timedelta(days=self.config.sessionMaxDays),
            ip=new.client.ip,
            userAgent=new.client.userAgent,
        )
        return IssuedSession(token=token, sessionId=(await self.sessions.add(row)).id)

    # The live session for a cookie token, or None. A session past any of its
    # limits, or whose user was deactivated, is ended here. last_seen_at is
    # written at most once a minute.
    async def resolve(self, token: str) -> SessionWithUser | None:
        found = await self.sessions.findByTokenHash(hashToken(token))
        if found is None:
            return None
        now = nowUtc()
        if not found.user.isActive or await self.hasLapsed(found.session, now):
            await self.sessions.revoke(found.session.id, now)
            return None
        if now - found.session.lastSeenAt >= timedelta(seconds=LAST_SEEN_WRITE_SECONDS):
            await self.sessions.touch(found.session.id, now)
        return found

    # Past its 7-day end, idle too long (shorter once a phone has scanned with
    # it), or a 2FA step left unfinished for too long.
    async def hasLapsed(self, row: LoginSession, now: datetime) -> bool:
        idle = now - row.lastSeenAt
        if now >= row.expiresAt or idle > timedelta(hours=self.config.sessionIdleHours):
            return True
        if row.mfaState == "pending" and now - row.createdAt > timedelta(
            minutes=MFA_PENDING_MINUTES
        ):
            return True
        if row.scannedAt is None:
            return False
        scanIdle = await self.settings.getInt(SETTING_SCAN_IDLE_MINUTES)
        return idle > timedelta(minutes=scanIdle)

    # Give the session a new token (after 2FA, so a token seen before sign-in
    # finished is worthless). mfaVerified also marks its 2FA as done.
    async def rotate(self, sessionId: int, mfaVerified: bool) -> str:
        token = newSessionToken()
        rotation = TokenRotation(
            sessionId=sessionId,
            tokenHash=hashToken(token),
            verifiedAt=nowUtc() if mfaVerified else None,
        )
        await self.sessions.rotateToken(rotation)
        return token

    # Count a wrong 2FA code. Returns True when that was one too many and the
    # session was ended.
    async def recordMfaFailure(self, sessionId: int) -> bool:
        failures = await self.sessions.addMfaFailure(sessionId)
        if failures < MFA_MAX_FAILURES:
            return False
        await self.sessions.revoke(sessionId, nowUtc())
        return True

    async def markStepUp(self, sessionId: int) -> None:
        await self.sessions.markStepUp(sessionId, nowUtc())

    # Whether a 2FA code was typed recently enough for a risky action.
    async def stepUpIsFresh(self, mfaVerifiedAt: datetime | None) -> bool:
        if mfaVerifiedAt is None:
            return False
        minutes = await self.settings.getInt(SETTING_MFA_STEP_UP_MINUTES)
        return nowUtc() - mfaVerifiedAt <= timedelta(minutes=minutes)

    async def listLive(self, userId: int) -> Sequence[LoginSession]:
        return await self.sessions.listLive(userId, nowUtc())

    async def end(self, sessionId: int) -> bool:
        return await self.sessions.revoke(sessionId, nowUtc())

    # End one of the user's own sessions. False when it isn't theirs or already ended.
    async def endOwn(self, userId: int, sessionId: int) -> bool:
        row = await self.sessions.getById(sessionId)
        if row is None or row.userId != userId:
            return False
        return await self.sessions.revoke(sessionId, nowUtc())

    async def endAll(self, userId: int, exceptSessionId: int | None) -> int:
        return await self.sessions.revokeAllForUser(userId, nowUtc(), exceptSessionId)

    # True when no other session of the user in the last 90 days came from the
    # same browser and network (/24 for IPv4, /64 for IPv6). A user's very
    # first sign-in isn't "new": there is nothing to compare with.
    async def isNewDevice(self, userId: int, sessionId: int, client: ClientInfo) -> bool:
        network = networkOf(client.ip)
        if network is None or not await self.sessions.hasOtherSessions(userId, sessionId):
            return False
        query = DeviceQuery(
            userId=userId,
            userAgent=client.userAgent,
            network=network,
            since=nowUtc() - timedelta(days=NEW_DEVICE_LOOKBACK_DAYS),
            excludeSessionId=sessionId,
        )
        return not await self.sessions.seenDevice(query)


# The /24 (IPv4) or /64 (IPv6) network around an address, or None when unknown.
def networkOf(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    prefix = NEW_DEVICE_IPV4_PREFIX if address.version == 4 else NEW_DEVICE_IPV6_PREFIX
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))
