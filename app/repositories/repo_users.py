# Users and their failed-login counters (users, login_failures).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from sqlalchemy import Select, Table, case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.core.pagination import PageParams, PageResult
from app.models.model_users import LoginFailure, User, UserMfa
from app.repositories.base_repository import BaseRepository, rowCount
from app.schemas.schema_users import UserFilters


# A user with whether their 2FA is turned on.
@dataclass(frozen=True)
class UserRow:
    user: User
    mfaEnabled: bool
    # the latest end of a failed-login lock on the user's email that hasn't
    # ended yet (locks are per email and IP), or None when not locked
    lockedUntil: datetime | None


# A user, whether their 2FA is on, and their lock end (see UserRow).
type UserRowSelect = Select[User, bool, datetime | None]


class UserRepositoryInf(ABC):
    @abstractmethod
    async def getById(self, userId: int) -> User | None: ...

    @abstractmethod
    async def getByEmail(self, email: str) -> User | None: ...

    @abstractmethod
    async def lockById(self, userId: int) -> User | None: ...

    @abstractmethod
    async def lockActiveAdmins(self) -> Sequence[User]: ...

    @abstractmethod
    async def listActiveAdmins(self) -> Sequence[User]: ...

    @abstractmethod
    async def listActive(self) -> Sequence[User]: ...

    @abstractmethod
    async def emailTaken(self, email: str, exceptUserId: int | None) -> bool: ...

    @abstractmethod
    async def pageUsers(self, filters: UserFilters, params: PageParams) -> PageResult[UserRow]: ...

    @abstractmethod
    async def getRow(self, userId: int) -> UserRow | None: ...

    @abstractmethod
    async def getRowByEmail(self, email: str) -> UserRow | None: ...

    @abstractmethod
    async def add(self, row: User) -> User: ...


class UserRepository(BaseRepository[User], UserRepositoryInf):
    model = User

    async def getById(self, userId: int) -> User | None:
        return await self.get(userId)

    # Emails are stored as typed; they are compared without case.
    async def getByEmail(self, email: str) -> User | None:
        statement = select(User).where(func.lower(User.email) == email.lower())
        return (await self.session.scalars(statement)).first()

    # The user row, locked until the transaction ends.
    async def lockById(self, userId: int) -> User | None:
        return await self.get(userId, forUpdate=True)

    # Every active admin, locked in id order (no deadlock with another admin change).
    async def lockActiveAdmins(self) -> Sequence[User]:
        statement = (
            select(User)
            .where(User.role == "admin", User.isActive.is_(True))
            .order_by(User.id)
            .with_for_update()
        )
        return (await self.session.scalars(statement)).all()

    async def listActiveAdmins(self) -> Sequence[User]:
        statement = select(User).where(User.role == "admin", User.isActive.is_(True))
        return (await self.session.scalars(statement.order_by(User.id))).all()

    async def listActive(self) -> Sequence[User]:
        statement = select(User).where(User.isActive.is_(True))
        return (await self.session.scalars(statement.order_by(User.id))).all()

    async def emailTaken(self, email: str, exceptUserId: int | None) -> bool:
        statement = select(User.id).where(func.lower(User.email) == email.lower())
        if exceptUserId is not None:
            statement = statement.where(User.id != exceptUserId)
        return (await self.session.scalar(statement.limit(1))) is not None

    async def pageUsers(self, filters: UserFilters, params: PageParams) -> PageResult[UserRow]:
        statement = self.filtered(self.rowSelect(), filters).order_by(User.fullName, User.id)
        countStatement = select(func.count()).select_from(statement.order_by(None).subquery())
        total = await self.session.scalar(countStatement) or 0
        rows = await self.session.execute(statement.limit(params.limit).offset(params.offset))
        items = [
            UserRow(user=user, mfaEnabled=enabled, lockedUntil=until)
            for user, enabled, until in rows
        ]
        return PageResult(items=items, total=total)

    async def getRow(self, userId: int) -> UserRow | None:
        return await self.firstRow(self.rowSelect().where(User.id == userId))

    async def getRowByEmail(self, email: str) -> UserRow | None:
        return await self.firstRow(self.rowSelect().where(func.lower(User.email) == email.lower()))

    async def firstRow(self, statement: UserRowSelect) -> UserRow | None:
        row = (await self.session.execute(statement)).first()
        if row is None:
            return None
        user, enabled, until = row
        return UserRow(user=user, mfaEnabled=enabled, lockedUntil=until)

    # Each user with whether their 2FA is on and until when their email is locked.
    def rowSelect(self) -> UserRowSelect:
        enabled = case((UserMfa.enabledAt.is_not(None), True), else_=False)
        lockedUntil = (
            select(func.max(LoginFailure.lockedUntil))
            .where(
                LoginFailure.email == func.lower(func.btrim(User.email)),
                LoginFailure.lockedUntil > func.now(),
            )
            .correlate(User)
            .scalar_subquery()
        )
        return select(User, enabled, lockedUntil).outerjoin(UserMfa, UserMfa.userId == User.id)

    def filtered(self, statement: UserRowSelect, filters: UserFilters) -> UserRowSelect:
        if filters.search:
            pattern = f"%{filters.search}%"
            statement = statement.where(
                or_(User.fullName.ilike(pattern), User.email.ilike(pattern))
            )
        if filters.role:
            statement = statement.where(User.role == filters.role)
        if filters.isActive is not None:
            statement = statement.where(User.isActive.is_(filters.isActive))
        return statement


# The lockout rule a failure is counted against.
@dataclass(frozen=True)
class LockoutPolicy:
    maxFailures: int
    lockFor: timedelta
    window: timedelta


@dataclass(frozen=True)
class FailureCount:
    failures: int
    lockedUntil: datetime | None


class LoginFailureRepositoryInf(ABC):
    @abstractmethod
    async def lockedUntil(self, email: str, ip: str, now: datetime) -> datetime | None: ...

    @abstractmethod
    async def recordFailure(
        self, key: tuple[str, str], now: datetime, policy: LockoutPolicy
    ) -> FailureCount: ...

    @abstractmethod
    async def clearPair(self, email: str, ip: str) -> None: ...

    @abstractmethod
    async def clearEmail(self, email: str) -> int: ...

    @abstractmethod
    async def deleteQuiet(self, failedBefore: datetime, now: datetime) -> int: ...


class LoginFailureRepository(BaseRepository[LoginFailure], LoginFailureRepositoryInf):
    model = LoginFailure

    # When the email and IP pair is locked until, or None when it isn't locked now.
    async def lockedUntil(self, email: str, ip: str, now: datetime) -> datetime | None:
        statement = select(LoginFailure.lockedUntil).where(
            LoginFailure.email == email, LoginFailure.ip == ip, LoginFailure.lockedUntil > now
        )
        return await self.session.scalar(statement)

    # Count one failure for (email, ip) in one statement, so two parallel wrong
    # passwords both count. The count restarts after a quiet window, and
    # reaching the limit locks the pair.
    async def recordFailure(
        self, key: tuple[str, str], now: datetime, policy: LockoutPolicy
    ) -> FailureCount:
        table = cast(Table, LoginFailure.__table__)
        count = case((table.c.last_failed_at < now - policy.window, 1), else_=table.c.failures + 1)
        locked = case(
            (count >= policy.maxFailures, now + policy.lockFor), else_=table.c.locked_until
        )
        statement = (
            insert(table)
            .values(email=key[0], ip=key[1], failures=1, last_failed_at=now)
            .on_conflict_do_update(
                index_elements=["email", "ip"],
                set_={"failures": count, "last_failed_at": now, "locked_until": locked},
            )
            .returning(table.c.failures, table.c.locked_until)
        )
        row = (await self.session.execute(statement)).one()
        return FailureCount(failures=row[0], lockedUntil=row[1])

    async def clearPair(self, email: str, ip: str) -> None:
        await self.session.execute(
            delete(LoginFailure).where(LoginFailure.email == email, LoginFailure.ip == ip)
        )

    # Remove every pair for the email (the admin's Unlock). Returns how many were removed.
    async def clearEmail(self, email: str) -> int:
        result = await self.session.execute(
            delete(LoginFailure).where(LoginFailure.email == email).returning(LoginFailure.ip)
        )
        return len(result.all())

    # Delete pairs with no failure since failedBefore that aren't locked now.
    # Returns how many.
    async def deleteQuiet(self, failedBefore: datetime, now: datetime) -> int:
        statement = delete(LoginFailure).where(
            LoginFailure.lastFailedAt < failedBefore,
            or_(LoginFailure.lockedUntil.is_(None), LoginFailure.lockedUntil <= now),
        )
        return rowCount(await self.session.execute(statement))
