# The nightly clean-up (the cleanup job, 02:00): deletes rows that are no
# longer useful, in one transaction.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_auth import (
    LOGIN_FAILURE_RETENTION_HOURS,
    PENDING_SESSION_RETENTION_HOURS,
    SESSION_RETENTION_DAYS,
)
from app.constants.const_notify import OUTBOX_RETENTION_DAYS
from app.core.database import transaction
from app.pkg.utils.time import nowUtc
from app.repositories.repo_outbox import OutboxRepositoryInf
from app.repositories.repo_sessions import SessionRepositoryInf, StaleSessions
from app.repositories.repo_users import LoginFailureRepositoryInf


# How many rows of each kind were deleted.
@dataclass(frozen=True)
class CleanupReport:
    sessions: int
    loginFailures: int
    outbox: int


@dataclass(frozen=True)
class CleanupServiceDependencies:
    session: AsyncSession
    sessions: SessionRepositoryInf
    loginFailures: LoginFailureRepositoryInf
    outbox: OutboxRepositoryInf


class CleanupServiceInf(ABC):
    @abstractmethod
    async def run(self) -> CleanupReport: ...


class CleanupService(CleanupServiceInf):
    def __init__(self, deps: CleanupServiceDependencies) -> None:
        self.session = deps.session
        self.sessions = deps.sessions
        self.loginFailures = deps.loginFailures
        self.outbox = deps.outbox

    # Deletes: sessions not used for 90 days (kept that long for the
    # new-device check) and sign-ins that never finished 2FA; failed-login
    # rows quiet for a day and not locked; sent or expired messages older
    # than 90 days (dead ones stay for an admin).
    async def run(self) -> CleanupReport:
        now = nowUtc()
        stale = StaleSessions(
            seenBefore=now - timedelta(days=SESSION_RETENTION_DAYS),
            pendingBefore=now - timedelta(hours=PENDING_SESSION_RETENTION_HOURS),
        )
        async with transaction(self.session):
            sessions = await self.sessions.deleteStale(stale)
            loginFailures = await self.loginFailures.deleteQuiet(
                now - timedelta(hours=LOGIN_FAILURE_RETENTION_HOURS), now
            )
            outbox = await self.outbox.deleteFinished(now - timedelta(days=OUTBOX_RETENTION_DAYS))
        return CleanupReport(sessions=sessions, loginFailures=loginFailures, outbox=outbox)
