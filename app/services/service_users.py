# User accounts: the admin's Users screen (list, add, change, reset password,
# unlock) and the account lookups signing in needs. Every change locks the
# user's row first, takes the actor from the session and is audited.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_CREDENTIAL_RESET,
    ACTION_LOGIN_LOCKED,
    ACTION_USER_CREATE,
    ACTION_USER_UNLOCK,
    ACTION_USER_UPDATE,
    USER_AUDITED_FIELDS,
    AuditEntity,
)
from app.constants.const_auth import (
    LOGIN_FAILURE_WINDOW_MINUTES,
    LOGIN_LOCK_MINUTES,
    LOGIN_MAX_FAILURES,
)
from app.core.auth import Actor
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound
from app.core.errors.http import Forbidden
from app.core.pagination import Page, PageParams, PageResult
from app.core.permissions import PERMISSION_AREAS, ROLE_PERMISSIONS, Role
from app.core.security import hashPasswordAsync, newTemporaryPassword
from app.models.model_users import User
from app.pkg.utils.time import nowUtc
from app.repositories.repo_users import (
    FailureCount,
    LockoutPolicy,
    LoginFailureRepositoryInf,
    UserRepositoryInf,
    UserRow,
)
from app.schemas.schema_users import (
    RoleList,
    RoleOut,
    RolePermissionOut,
    TemporaryPasswordOut,
    UnlockOut,
    UserCreatedOut,
    UserCreateIn,
    UserFilters,
    UserOut,
    UserUpdateIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_sessions import SessionServiceInf

LOCKOUT_POLICY = LockoutPolicy(
    maxFailures=LOGIN_MAX_FAILURES,
    lockFor=timedelta(minutes=LOGIN_LOCK_MINUTES),
    window=timedelta(minutes=LOGIN_FAILURE_WINDOW_MINUTES),
)


# An admin account made from the command line, with a password the person typed.
@dataclass(frozen=True)
class AdminAccount:
    email: str
    fullName: str
    password: str


@dataclass(frozen=True)
class UserChange:
    userId: int
    body: UserUpdateIn


# Failed logins are counted per email and client address.
@dataclass(frozen=True)
class LoginKey:
    email: str
    ip: str


@dataclass(frozen=True)
class FailedLogin:
    key: LoginKey
    userId: int | None


@dataclass(frozen=True)
class UserServiceDependencies:
    session: AsyncSession
    users: UserRepositoryInf
    failures: LoginFailureRepositoryInf
    sessions: SessionServiceInf
    audit: AuditServiceInf


class UserServiceInf(ABC):
    @abstractmethod
    async def listUsers(self, filters: UserFilters, params: PageParams) -> Page[UserOut]: ...

    @abstractmethod
    async def createUser(self, actor: Actor, body: UserCreateIn) -> UserCreatedOut: ...

    @abstractmethod
    async def createAdmin(self, account: AdminAccount) -> UserOut: ...

    @abstractmethod
    async def updateUser(self, actor: Actor, change: UserChange) -> UserOut: ...

    @abstractmethod
    async def resetPassword(self, actor: Actor, userId: int) -> TemporaryPasswordOut: ...

    @abstractmethod
    async def unlock(self, actor: Actor, userId: int) -> UnlockOut: ...

    @abstractmethod
    def listRoles(self) -> RoleList: ...

    @abstractmethod
    async def findForLogin(self, email: str) -> UserRow | None: ...

    @abstractmethod
    async def lockedUntil(self, key: LoginKey) -> datetime | None: ...

    @abstractmethod
    async def recordFailedLogin(self, failed: FailedLogin) -> FailureCount: ...

    @abstractmethod
    async def clearFailedLogins(self, key: LoginKey) -> None: ...

    @abstractmethod
    async def recordLogin(self, userId: int) -> None: ...

    @abstractmethod
    async def setOwnPassword(self, userId: int, passwordHash: str) -> None: ...

    @abstractmethod
    async def lockAccount(self, userId: int) -> User: ...


class UserService(UserServiceInf):
    def __init__(self, dependencies: UserServiceDependencies) -> None:
        self.session = dependencies.session
        self.users = dependencies.users
        self.failures = dependencies.failures
        self.sessions = dependencies.sessions
        self.audit = dependencies.audit

    async def listUsers(self, filters: UserFilters, params: PageParams) -> Page[UserOut]:
        async with transaction(self.session):
            result = await self.users.pageUsers(filters, params)
        items = [toUserOut(row) for row in result.items]
        return Page[UserOut].build(PageResult(items=items, total=result.total), params)

    # Add a user with a temporary password they must change at first sign-in.
    # Raises ConflictError when the email is taken.
    async def createUser(self, actor: Actor, body: UserCreateIn) -> UserCreatedOut:
        temporary = newTemporaryPassword()
        passwordHash = await hashPasswordAsync(temporary)
        async with transaction(self.session):
            await self.ensureEmailFree(body.email, None)
            user = await self.users.add(
                User(
                    email=body.email,
                    fullName=body.fullName,
                    role=body.role,
                    passwordHash=passwordHash,
                )
            )
            summary = f"Added user {user.email} as {user.role}"
            await self.audit.record(actor, UserAudit(ACTION_USER_CREATE, summary).about(user))
            return UserCreatedOut(user=await self.loadOut(user.id), temporaryPassword=temporary)

    # The first admin (or a break-glass one), made with `python -m app.cli
    # create-admin`. The password needn't be changed; 2FA setup is forced at
    # first sign-in. Raises ValidationError for a bad password, ConflictError
    # when the email is taken.
    async def createAdmin(self, account: AdminAccount) -> UserOut:
        passwordHash = await hashPasswordAsync(account.password)
        async with transaction(self.session):
            await self.ensureEmailFree(account.email, None)
            user = User(
                email=account.email,
                fullName=account.fullName,
                role=Role.ADMIN.value,
                passwordHash=passwordHash,
                mustChangePassword=False,
            )
            user = await self.users.add(user)
            summary = f"Added admin {user.email} from the command line"
            await self.audit.record(
                Actor(userId=None, ip=None), UserAudit(ACTION_USER_CREATE, summary).about(user)
            )
            return await self.loadOut(user.id)

    # Change a user's email, name, role or active flag. Raises ResourceNotFound,
    # ConflictError (email taken, or the last active admin would be lost) and
    # Forbidden (an admin changing their own role or deactivating themselves).
    async def updateUser(self, actor: Actor, change: UserChange) -> UserOut:
        sent = change.body.model_dump(exclude_unset=True)
        async with transaction(self.session):
            if "role" in sent or "isActive" in sent:
                await self.users.lockActiveAdmins()
            user = await self.lockAccount(change.userId)
            ensureNotSelfDemotion(actor, user, sent)
            await self.ensureAdminRemains(user, sent)
            if "email" in sent:
                await self.ensureEmailFree(sent["email"], user.id)
            await self.applyChange(actor, user, sent)
            return await self.loadOut(user.id)

    # Save the sent fields; ending every session when the user is deactivated.
    async def applyChange(self, actor: Actor, user: User, sent: dict[str, Any]) -> None:
        old = {field: getattr(user, field) for field in USER_AUDITED_FIELDS}
        for field, value in sent.items():
            setattr(user, field, value)
        if sent.get("isActive") is False:
            await self.sessions.endAll(user.id, None)
        changes = changedFields(old, sent)
        if changes:
            summary = f"Changed {', '.join(sorted(changes))} of {user.email}"
            await self.audit.record(
                actor, UserAudit(ACTION_USER_UPDATE, summary, changes).about(user)
            )

    # Give the user a new temporary password and sign them out everywhere.
    # Raises Forbidden for one's own account (use change password instead).
    async def resetPassword(self, actor: Actor, userId: int) -> TemporaryPasswordOut:
        if actor.userId == userId:
            raise Forbidden("Use change password for your own account")
        temporary = newTemporaryPassword()
        passwordHash = await hashPasswordAsync(temporary)
        async with transaction(self.session):
            user = await self.lockAccount(userId)
            user.passwordHash = passwordHash
            user.mustChangePassword = True
            await self.sessions.endAll(user.id, None)
            summary = f"Reset the password of {user.email}"
            await self.audit.record(actor, UserAudit(ACTION_CREDENTIAL_RESET, summary).about(user))
        return TemporaryPasswordOut(temporaryPassword=temporary)

    # Clear every failed-login lock on the user's email, from any address.
    async def unlock(self, actor: Actor, userId: int) -> UnlockOut:
        async with transaction(self.session):
            user = await self.lockAccount(userId)
            cleared = await self.failures.clearEmail(user.email.lower())
            summary = f"Unlocked sign-in for {user.email}"
            await self.audit.record(actor, UserAudit(ACTION_USER_UNLOCK, summary).about(user))
        return UnlockOut(cleared=cleared)

    # Each role with its permissions, grouped by area, for the Users screen.
    def listRoles(self) -> RoleList:
        roles = [
            RoleOut(
                role=role.value,
                permissions=[
                    RolePermissionOut(
                        area=PERMISSION_AREAS[permission], permission=permission.value
                    )
                    for permission in sorted(ROLE_PERMISSIONS[role])
                ],
            )
            for role in Role
        ]
        return RoleList(items=roles)

    async def findForLogin(self, email: str) -> UserRow | None:
        return await self.users.getRowByEmail(email)

    async def lockedUntil(self, key: LoginKey) -> datetime | None:
        return await self.failures.lockedUntil(key.email, key.ip, nowUtc())

    # Count a failed login; the failure that locks the pair is audited.
    async def recordFailedLogin(self, failed: FailedLogin) -> FailureCount:
        key = (failed.key.email, failed.key.ip)
        count = await self.failures.recordFailure(key, nowUtc(), LOCKOUT_POLICY)
        if count.failures == LOCKOUT_POLICY.maxFailures:
            entry = AuditEntry(
                action=ACTION_LOGIN_LOCKED,
                entityType=AuditEntity.USER,
                entityId=failed.userId,
                summary=f"Sign-in locked for {failed.key.email} after {count.failures} failures",
            )
            await self.audit.record(Actor(userId=None, ip=failed.key.ip), entry)
        return count

    async def clearFailedLogins(self, key: LoginKey) -> None:
        await self.failures.clearPair(key.email, key.ip)

    async def recordLogin(self, userId: int) -> None:
        user = await self.users.getById(userId)
        if user is not None:
            user.lastLoginAt = nowUtc()

    # Save a password the user chose themselves; it no longer must be changed.
    async def setOwnPassword(self, userId: int, passwordHash: str) -> None:
        user = await self.lockAccount(userId)
        user.passwordHash = passwordHash
        user.mustChangePassword = False

    # The user's row, locked until the transaction ends. Raises ResourceNotFound.
    async def lockAccount(self, userId: int) -> User:
        user = await self.users.lockById(userId)
        if user is None:
            raise ResourceNotFound("User not found")
        return user

    async def loadOut(self, userId: int) -> UserOut:
        row = await self.users.getRow(userId)
        if row is None:
            raise ResourceNotFound("User not found")
        return toUserOut(row)

    async def ensureEmailFree(self, email: str, exceptUserId: int | None) -> None:
        if await self.users.emailTaken(email, exceptUserId):
            raise ConflictError("A user with this email already exists")

    # The active admins are already locked; refuse a change that would leave none.
    async def ensureAdminRemains(self, user: User, sent: dict[str, Any]) -> None:
        losesAdmin = (
            sent.get("role", user.role) != Role.ADMIN or sent.get("isActive", True) is False
        )
        if user.role != Role.ADMIN or not user.isActive or not losesAdmin:
            return
        if len(await self.users.listActiveAdmins()) <= 1:
            raise ConflictError("At least one active admin must remain")


# An admin can't take away their own admin role or deactivate themselves.
def ensureNotSelfDemotion(actor: Actor, user: User, sent: dict[str, Any]) -> None:
    if actor.userId != user.id:
        return
    if sent.get("role", user.role) != user.role or sent.get("isActive", True) is False:
        raise Forbidden("You can't change your own role or deactivate your own account")


# An audit entry about a user, before the user it is about is known.
@dataclass(frozen=True)
class UserAudit:
    action: str
    summary: str
    changes: dict[str, Any] | None = None

    def about(self, user: User) -> AuditEntry:
        return AuditEntry(
            action=self.action,
            entityType=AuditEntity.USER,
            entityId=user.id,
            summary=self.summary,
            changes=self.changes,
        )


def toUserOut(row: UserRow) -> UserOut:
    user = row.user
    return UserOut(
        id=user.id,
        email=user.email,
        fullName=user.fullName,
        role=user.role,
        isActive=user.isActive,
        mustChangePassword=user.mustChangePassword,
        mfaEnabled=row.mfaEnabled,
        lockedUntil=row.lockedUntil,
        lastLoginAt=user.lastLoginAt,
        createdAt=user.createdAt,
    )
