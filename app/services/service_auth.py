# Signing in and out, the signed-in user, changing one's own password and
# managing one's own sessions. authenticate() turns a cookie into an
# AuthContext on every request.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_CREDENTIAL_CHANGE,
    ACTION_LOGIN,
    ACTION_LOGOUT,
    ACTION_SESSION_REVOKE,
    ACTION_SESSION_REVOKE_OTHERS,
    AuditEntity,
)
from app.constants.const_auth import UNKNOWN_CLIENT_IP, MfaMode
from app.constants.const_notify import SUBJECT_NEW_DEVICE, TEMPLATE_NEW_DEVICE
from app.constants.const_settings import SETTING_MFA_MODE
from app.core.auth import Actor, AuthContext, ClientInfo, StageFacts, asksForCode, stageOf
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.errors.http import RateLimited, Unauthorized
from app.core.permissions import Role, permissionsOf
from app.core.security import (
    checkPasswordRules,
    dummyPasswordHashAsync,
    hashPasswordAsync,
    verifyPasswordAsync,
)
from app.pkg.utils.time import formatRfc3339, nowUtc
from app.repositories.repo_sessions import SessionWithUser
from app.repositories.repo_users import UserRow
from app.schemas.schema_auth import (
    ChangePasswordIn,
    LoginIn,
    MeOut,
    RevokedOut,
    SessionList,
    SessionOut,
)
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_notify import NotifyServiceInf, SecurityAlert, recipientOf
from app.services.service_sessions import IssuedSession, NewSession, SessionServiceInf
from app.services.service_settings import SettingsServiceInf
from app.services.service_users import FailedLogin, LoginKey, UserServiceInf


@dataclass(frozen=True)
class LoginRequest:
    body: LoginIn
    client: ClientInfo


# A new session: its cookie token and who it belongs to.
@dataclass(frozen=True)
class SignedIn:
    token: str
    me: MeOut


# What one login attempt led to: a session, or a refusal (with the lock end
# when the email and address are locked out).
@dataclass(frozen=True)
class LoginOutcome:
    issued: IssuedSession | None = None
    lockedUntil: datetime | None = None


# A sign-in that just succeeded, for the new-device check.
@dataclass(frozen=True)
class SignInFacts:
    row: UserRow
    sessionId: int
    client: ClientInfo


@dataclass(frozen=True)
class AuthServiceDependencies:
    session: AsyncSession
    users: UserServiceInf
    sessions: SessionServiceInf
    audit: AuditServiceInf
    notify: NotifyServiceInf
    settings: SettingsServiceInf


class AuthServiceInf(ABC):
    @abstractmethod
    async def authenticate(self, token: str | None, ip: str | None) -> AuthContext: ...

    @abstractmethod
    async def login(self, request: LoginRequest) -> SignedIn: ...

    @abstractmethod
    async def logout(self, context: AuthContext) -> None: ...

    @abstractmethod
    def me(self, context: AuthContext) -> MeOut: ...

    @abstractmethod
    async def changePassword(self, context: AuthContext, body: ChangePasswordIn) -> str: ...

    @abstractmethod
    async def listSessions(self, context: AuthContext) -> SessionList: ...

    @abstractmethod
    async def revokeSession(self, context: AuthContext, sessionId: int) -> None: ...

    @abstractmethod
    async def revokeOtherSessions(self, context: AuthContext) -> RevokedOut: ...


class AuthService(AuthServiceInf):
    def __init__(self, dependencies: AuthServiceDependencies) -> None:
        self.session = dependencies.session
        self.users = dependencies.users
        self.sessions = dependencies.sessions
        self.audit = dependencies.audit
        self.notify = dependencies.notify
        self.settings = dependencies.settings

    # The caller behind a session cookie. Raises Unauthorized without a live session.
    async def authenticate(self, token: str | None, ip: str | None) -> AuthContext:
        if not token:
            raise Unauthorized()
        async with transaction(self.session):
            found = await self.sessions.resolve(token)
            mode = await self.mfaMode() if found is not None else MfaMode.ADMINS
        if found is None:
            raise Unauthorized("Your session has ended. Sign in again")
        return contextOf(found, SessionAccess(ip=ip, mfaMode=mode))

    async def mfaMode(self) -> MfaMode:
        return MfaMode(await self.settings.getText(SETTING_MFA_MODE))

    # Check the email and password and open a session (pending its 2FA step
    # when the user has 2FA). A wrong email and a wrong password get the same
    # answer and take the same time. Raises Unauthorized, or RateLimited while
    # the email and address are locked out; failures are saved either way.
    async def login(self, request: LoginRequest) -> SignedIn:
        key = LoginKey(email=request.body.email, ip=request.client.ip or UNKNOWN_CLIENT_IP)
        async with transaction(self.session):
            outcome = await self.attemptLogin(request, key)
        if outcome.lockedUntil is not None:
            raise RateLimited(data={"retryAfterSeconds": secondsUntil(outcome.lockedUntil)})
        if outcome.issued is None:
            raise Unauthorized("Wrong email or password")
        return SignedIn(
            token=outcome.issued.token, me=await self.meForToken(outcome.issued.token, request)
        )

    async def attemptLogin(self, request: LoginRequest, key: LoginKey) -> LoginOutcome:
        lockedUntil = await self.users.lockedUntil(key)
        if lockedUntil is not None:
            return LoginOutcome(lockedUntil=lockedUntil)
        row = await self.users.findForLogin(key.email)
        if row is None or not await self.passwordMatches(row, request.body.password):
            await self.users.recordFailedLogin(
                FailedLogin(key=key, userId=row.user.id if row else None)
            )
            return LoginOutcome()
        await self.users.clearFailedLogins(key)
        return LoginOutcome(issued=await self.openSession(row, request.client))

    # An unknown email still costs one bcrypt check, against a dummy hash.
    async def passwordMatches(self, row: UserRow | None, password: str) -> bool:
        passwordHash = row.user.passwordHash if row else await dummyPasswordHashAsync()
        matches = await verifyPasswordAsync(password, passwordHash)
        return matches and row is not None and row.user.isActive

    async def openSession(self, row: UserRow, client: ClientInfo) -> IssuedSession:
        mfaPending = asksForCode(await self.mfaMode(), row.mfaEnabled)
        issued = await self.sessions.start(
            NewSession(userId=row.user.id, mfaPending=mfaPending, client=client)
        )
        await self.users.recordLogin(row.user.id)
        entry = AuditEntry(
            action=ACTION_LOGIN,
            entityType=AuditEntity.SESSION,
            entityId=issued.sessionId,
            summary=f"Signed in as {row.user.email}",
        )
        auditId = await self.audit.record(Actor(userId=row.user.id, ip=client.ip), entry)
        await self.alertIfNewDevice(
            SignInFacts(row=row, sessionId=issued.sessionId, client=client), auditId
        )
        return issued

    # Email the user when they sign in from a browser and network not seen lately.
    async def alertIfNewDevice(self, facts: SignInFacts, auditId: int) -> None:
        user = facts.row.user
        if not await self.sessions.isNewDevice(user.id, facts.sessionId, facts.client):
            return
        details = {
            "ip": facts.client.ip,
            "device": facts.client.userAgent,
            "at": formatRfc3339(nowUtc()),
        }
        alert = SecurityAlert(
            template=TEMPLATE_NEW_DEVICE,
            subject=SUBJECT_NEW_DEVICE,
            auditId=auditId,
            details=details,
        )
        await self.notify.queueSecurityAlert(recipientOf(user), alert)

    async def meForToken(self, token: str, request: LoginRequest) -> MeOut:
        return self.me(await self.authenticate(token, request.client.ip))

    async def logout(self, context: AuthContext) -> None:
        async with transaction(self.session):
            await self.sessions.end(context.sessionId)
            entry = AuditEntry(
                action=ACTION_LOGOUT,
                entityType=AuditEntity.SESSION,
                entityId=context.sessionId,
                summary=f"Signed out {context.email}",
            )
            await self.audit.record(context.actor(), entry)

    def me(self, context: AuthContext) -> MeOut:
        return MeOut(
            id=context.userId,
            email=context.email,
            fullName=context.fullName,
            role=context.role.value,
            permissions=permissionsOf(context.role),
            stage=context.stage.value,
            mfaEnabled=context.mfaEnabled,
            mfaMode=context.mfaMode.value,
        )

    # Change one's own password. Every other session ends and this one gets a
    # new token (returned). Raises ValidationError for a wrong current
    # password, a new one equal to it, or one breaking the length rules.
    async def changePassword(self, context: AuthContext, body: ChangePasswordIn) -> str:
        ensureNewPasswordUsable(body)
        newHash = await hashPasswordAsync(body.newPassword)
        async with transaction(self.session):
            user = await self.users.lockAccount(context.userId)
            if not await verifyPasswordAsync(body.currentPassword, user.passwordHash):
                raise ValidationError.ofField("currentPassword", "Current password is not right")
            await self.users.setOwnPassword(user.id, newHash)
            await self.sessions.endAll(user.id, context.sessionId)
            token = await self.sessions.rotate(context.sessionId, mfaVerified=False)
            entry = AuditEntry(
                action=ACTION_CREDENTIAL_CHANGE,
                entityType=AuditEntity.USER,
                entityId=user.id,
                summary="Changed own password",
            )
            await self.audit.record(context.actor(), entry)
        return token

    async def listSessions(self, context: AuthContext) -> SessionList:
        async with transaction(self.session):
            rows = await self.sessions.listLive(context.userId)
        return SessionList(
            items=[
                SessionOut(
                    id=row.id,
                    device=row.userAgent,
                    ip=str(row.ip) if row.ip is not None else None,
                    createdAt=row.createdAt,
                    lastSeenAt=row.lastSeenAt,
                    isCurrent=row.id == context.sessionId,
                )
                for row in rows
            ]
        )

    # End one of one's own sessions. Raises ResourceNotFound when it isn't
    # the caller's or has already ended.
    async def revokeSession(self, context: AuthContext, sessionId: int) -> None:
        async with transaction(self.session):
            if not await self.sessions.endOwn(context.userId, sessionId):
                raise ResourceNotFound("Session not found")
            entry = AuditEntry(
                action=ACTION_SESSION_REVOKE,
                entityType=AuditEntity.SESSION,
                entityId=sessionId,
                summary="Signed out one session",
            )
            await self.audit.record(context.actor(), entry)

    async def revokeOtherSessions(self, context: AuthContext) -> RevokedOut:
        async with transaction(self.session):
            revoked = await self.sessions.endAll(context.userId, context.sessionId)
            entry = AuditEntry(
                action=ACTION_SESSION_REVOKE_OTHERS,
                entityType=AuditEntity.USER,
                entityId=context.userId,
                summary=f"Signed out {revoked} other sessions",
            )
            await self.audit.record(context.actor(), entry)
        return RevokedOut(revoked=revoked)


# Where a request came from, and the 2FA mode in force.
@dataclass(frozen=True)
class SessionAccess:
    ip: str | None
    mfaMode: MfaMode


def contextOf(found: SessionWithUser, access: SessionAccess) -> AuthContext:
    user = found.user
    role = Role(user.role)
    facts = StageFacts(
        mfaState=found.session.mfaState,
        role=role,
        mfaEnabled=found.mfaEnabled,
        mustChangePassword=user.mustChangePassword,
        mfaMode=access.mfaMode,
    )
    return AuthContext(
        sessionId=found.session.id,
        userId=user.id,
        email=user.email,
        fullName=user.fullName,
        role=role,
        stage=stageOf(facts),
        mfaEnabled=found.mfaEnabled,
        mfaVerifiedAt=found.session.mfaVerifiedAt,
        ip=access.ip,
        mfaMode=access.mfaMode,
    )


def ensureNewPasswordUsable(body: ChangePasswordIn) -> None:
    if body.newPassword == body.currentPassword:
        raise ValidationError.ofField(
            "newPassword", "The new password must differ from the current one"
        )
    try:
        checkPasswordRules(body.newPassword)
    except ValidationError as err:
        raise ValidationError.ofField("newPassword", err.message) from err


def secondsUntil(moment: datetime) -> int:
    return max(1, int((moment - nowUtc()).total_seconds()))
