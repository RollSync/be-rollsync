# Login sessions (sessions).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, case, cast, delete, or_, select, update
from sqlalchemy.dialects.postgresql import CIDR

from app.models.model_users import LoginSession, User, UserMfa
from app.repositories.base_repository import BaseRepository, rowCount


# A live session with its user and whether the user's 2FA is on.
@dataclass(frozen=True)
class SessionWithUser:
    session: LoginSession
    user: User
    mfaEnabled: bool


# A new cookie token for a session; verifiedAt also marks its 2FA as done.
@dataclass(frozen=True)
class TokenRotation:
    sessionId: int
    tokenHash: bytes
    verifiedAt: datetime | None


# Which old sessions the nightly clean-up deletes: any not seen since
# seenBefore, and sign-ins still waiting for their 2FA code that started before
# pendingBefore.
@dataclass(frozen=True)
class StaleSessions:
    seenBefore: datetime
    pendingBefore: datetime


# What an earlier session must share with this sign-in to count as the same device.
@dataclass(frozen=True)
class DeviceQuery:
    userId: int
    userAgent: str | None
    network: str
    since: datetime
    excludeSessionId: int


class SessionRepositoryInf(ABC):
    @abstractmethod
    async def findByTokenHash(self, tokenHash: bytes) -> SessionWithUser | None: ...

    @abstractmethod
    async def getById(self, sessionId: int) -> LoginSession | None: ...

    @abstractmethod
    async def add(self, row: LoginSession) -> LoginSession: ...

    @abstractmethod
    async def touch(self, sessionId: int, now: datetime) -> None: ...

    @abstractmethod
    async def revoke(self, sessionId: int, now: datetime) -> bool: ...

    @abstractmethod
    async def revokeAllForUser(self, userId: int, now: datetime, exceptId: int | None) -> int: ...

    @abstractmethod
    async def listLive(self, userId: int, now: datetime) -> Sequence[LoginSession]: ...

    @abstractmethod
    async def addMfaFailure(self, sessionId: int) -> int: ...

    @abstractmethod
    async def markStepUp(self, sessionId: int, now: datetime) -> None: ...

    @abstractmethod
    async def seenDevice(self, query: DeviceQuery) -> bool: ...

    @abstractmethod
    async def deleteStale(self, stale: StaleSessions) -> int: ...

    @abstractmethod
    async def hasOtherSessions(self, userId: int, excludeSessionId: int) -> bool: ...

    @abstractmethod
    async def rotateToken(self, rotation: TokenRotation) -> None: ...


class SessionRepository(BaseRepository[LoginSession], SessionRepositoryInf):
    model = LoginSession

    # The session for a cookie token, unless it was revoked.
    async def findByTokenHash(self, tokenHash: bytes) -> SessionWithUser | None:
        enabled = case((UserMfa.enabledAt.is_not(None), True), else_=False)
        statement = (
            select(LoginSession, User, enabled)
            .join(User, User.id == LoginSession.userId)
            .outerjoin(UserMfa, UserMfa.userId == User.id)
            .where(LoginSession.tokenHash == tokenHash, LoginSession.revokedAt.is_(None))
        )
        row = (await self.session.execute(statement)).first()
        return SessionWithUser(session=row[0], user=row[1], mfaEnabled=row[2]) if row else None

    async def getById(self, sessionId: int) -> LoginSession | None:
        return await self.get(sessionId)

    async def touch(self, sessionId: int, now: datetime) -> None:
        await self.session.execute(
            update(LoginSession).where(LoginSession.id == sessionId).values(lastSeenAt=now)
        )

    # Whether a live session was revoked by this call.
    async def revoke(self, sessionId: int, now: datetime) -> bool:
        statement = (
            update(LoginSession)
            .where(LoginSession.id == sessionId, LoginSession.revokedAt.is_(None))
            .values(revokedAt=now)
            .returning(LoginSession.id)
        )
        return (await self.session.execute(statement)).first() is not None

    # Revoke the user's live sessions, except one. Returns how many were revoked.
    async def revokeAllForUser(self, userId: int, now: datetime, exceptId: int | None) -> int:
        statement = update(LoginSession).where(
            LoginSession.userId == userId, LoginSession.revokedAt.is_(None)
        )
        if exceptId is not None:
            statement = statement.where(LoginSession.id != exceptId)
        result = await self.session.execute(
            statement.values(revokedAt=now).returning(LoginSession.id)
        )
        return len(result.all())

    async def listLive(self, userId: int, now: datetime) -> Sequence[LoginSession]:
        statement = (
            select(LoginSession)
            .where(
                LoginSession.userId == userId,
                LoginSession.revokedAt.is_(None),
                LoginSession.expiresAt > now,
            )
            .order_by(LoginSession.lastSeenAt.desc())
        )
        return (await self.session.scalars(statement)).all()

    # Count one wrong 2FA code; returns the session's total.
    async def addMfaFailure(self, sessionId: int) -> int:
        statement = (
            update(LoginSession)
            .where(LoginSession.id == sessionId)
            .values(mfaFailures=LoginSession.mfaFailures + 1)
            .returning(LoginSession.mfaFailures)
        )
        return int((await self.session.execute(statement)).scalar_one())

    async def markStepUp(self, sessionId: int, now: datetime) -> None:
        await self.session.execute(
            update(LoginSession)
            .where(LoginSession.id == sessionId)
            .values(mfaState="verified", mfaVerifiedAt=now, mfaFailures=0)
        )

    # Whether the user had another session since `since` from the same browser and network.
    async def seenDevice(self, query: DeviceQuery) -> bool:
        statement = select(LoginSession.id).where(
            LoginSession.userId == query.userId,
            LoginSession.id != query.excludeSessionId,
            LoginSession.createdAt >= query.since,
            LoginSession.userAgent.is_not_distinct_from(query.userAgent),
            LoginSession.ip.op("<<=")(cast(query.network, CIDR)),
        )
        return (await self.session.scalar(statement.limit(1))) is not None

    # Delete old sessions. Returns how many.
    async def deleteStale(self, stale: StaleSessions) -> int:
        statement = delete(LoginSession).where(
            or_(
                LoginSession.lastSeenAt < stale.seenBefore,
                and_(
                    LoginSession.mfaState == "pending",
                    LoginSession.createdAt < stale.pendingBefore,
                ),
            )
        )
        return rowCount(await self.session.execute(statement))

    async def hasOtherSessions(self, userId: int, excludeSessionId: int) -> bool:
        statement = select(LoginSession.id).where(
            LoginSession.userId == userId, LoginSession.id != excludeSessionId
        )
        return (await self.session.scalar(statement.limit(1))) is not None

    async def rotateToken(self, rotation: TokenRotation) -> None:
        values: dict[str, object] = {"tokenHash": rotation.tokenHash}
        if rotation.verifiedAt is not None:
            values |= {
                "mfaState": "verified",
                "mfaVerifiedAt": rotation.verifiedAt,
                "mfaFailures": 0,
            }
        await self.session.execute(
            update(LoginSession).where(LoginSession.id == rotation.sessionId).values(**values)
        )
