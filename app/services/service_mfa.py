# Two-factor sign-in with an authenticator app: setting it up, the second step
# of signing in, step-up before risky actions, recovery codes, and an admin's
# reset. A wrong code is counted on the session; too many end it.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_MFA_ENABLE,
    ACTION_MFA_RESET,
    ACTION_RECOVERY_CODE_USED,
    ACTION_RECOVERY_CODES,
    MFA_AUDIT_SUMMARIES,
    AuditEntity,
)
from app.constants.const_auth import RECOVERY_CODE_COUNT
from app.constants.const_notify import SUBJECT_MFA_RESET, TEMPLATE_MFA_RESET
from app.core.auth import Actor, AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ValidationError
from app.core.errors.http import Forbidden, Unauthorized
from app.models.model_users import UserMfa
from app.pkg.mfa.recovery_codes import RecoveryCodesInf
from app.pkg.mfa.secret_box import SecretBoxInf
from app.pkg.mfa.totp import TotpCodesInf
from app.pkg.utils.time import formatRfc3339, nowUtc
from app.repositories.repo_mfa import MfaRepositoryInf
from app.schemas.schema_auth import MfaSetupOut, MfaVerifyIn, RecoveryCodesOut
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_notify import NotifyServiceInf, SecurityAlert, recipientOf
from app.services.service_sessions import SessionServiceInf
from app.services.service_users import UserServiceInf


# The pieces that make and check codes.
@dataclass(frozen=True)
class MfaCodeTools:
    totp: TotpCodesInf
    box: SecretBoxInf
    recovery: RecoveryCodesInf


@dataclass(frozen=True)
class MfaServiceDependencies:
    session: AsyncSession
    mfa: MfaRepositoryInf
    sessions: SessionServiceInf
    users: UserServiceInf
    audit: AuditServiceInf
    notify: NotifyServiceInf
    tools: MfaCodeTools


# 2FA was turned on: the session's new cookie token and the recovery codes (shown once).
@dataclass(frozen=True)
class EnabledMfa:
    token: str
    codes: RecoveryCodesOut


# The result of checking a code: whether it passed, and whether a recovery code did it.
@dataclass(frozen=True)
class CodeCheck:
    passed: bool
    usedRecoveryCode: bool = False


class MfaServiceInf(ABC):
    @abstractmethod
    async def setup(self, context: AuthContext) -> MfaSetupOut: ...

    @abstractmethod
    async def enable(self, context: AuthContext, code: str) -> EnabledMfa: ...

    @abstractmethod
    async def verify(self, context: AuthContext, body: MfaVerifyIn) -> str: ...

    @abstractmethod
    async def stepUp(self, context: AuthContext, code: str) -> None: ...

    @abstractmethod
    async def newRecoveryCodes(self, context: AuthContext) -> RecoveryCodesOut: ...

    @abstractmethod
    async def resetForUser(self, actor: Actor, userId: int) -> None: ...


class MfaService(MfaServiceInf):
    def __init__(self, dependencies: MfaServiceDependencies) -> None:
        self.session = dependencies.session
        self.mfa = dependencies.mfa
        self.sessions = dependencies.sessions
        self.users = dependencies.users
        self.audit = dependencies.audit
        self.notify = dependencies.notify
        self.tools = dependencies.tools

    # Start (or restart) setup: a new secret, shown as text and as the QR
    # link. 2FA stays off until enable() gets a code made from it. Raises
    # ConflictError when 2FA is already on.
    async def setup(self, context: AuthContext) -> MfaSetupOut:
        if context.mfaEnabled:
            raise ConflictError("Two-factor sign-in is already on")
        secret = self.tools.totp.newSecret()
        async with transaction(self.session):
            await self.mfa.saveUnconfirmedSecret(
                context.userId, self.tools.box.seal(secret.encode())
            )
        uri = self.tools.totp.provisioningUri(secret, context.email)
        return MfaSetupOut(secret=secret, otpauthUri=uri)

    # Turn 2FA on with a first code from the app. The session counts as
    # verified and gets a new token; the recovery codes are returned once.
    # Raises ConflictError without a setup in progress, ValidationError for a wrong code.
    async def enable(self, context: AuthContext, code: str) -> EnabledMfa:
        async with transaction(self.session):
            row = await self.mfa.getForUser(context.userId)
            if row is None or row.enabledAt is not None:
                raise ConflictError("Start two-factor setup first")
            if not await self.claimCode(row, code):
                raise wrongCode()
            codes = await self.replaceRecoveryCodes(context.userId)
            token = await self.sessions.rotate(context.sessionId, mfaVerified=True)
            await self.audit.record(context.actor(), mfaEntry(ACTION_MFA_ENABLE, context.userId))
        return EnabledMfa(token=token, codes=codes)

    # The second step of signing in. Returns the session's new token. A wrong
    # code is counted and the count is saved even though the call fails.
    async def verify(self, context: AuthContext, body: MfaVerifyIn) -> str:
        async with transaction(self.session):
            check = await self.checkSecondFactor(context, body)
            token = (
                await self.sessions.rotate(context.sessionId, mfaVerified=True)
                if check.passed
                else None
            )
            ended = (
                False if check.passed else await self.sessions.recordMfaFailure(context.sessionId)
            )
        if token is None:
            raise tooManyCodes() if ended else wrongCode()
        return token

    # A fresh code before a risky action; it then counts for the step-up window.
    async def stepUp(self, context: AuthContext, code: str) -> None:
        if not context.mfaEnabled:
            raise ConflictError("Turn on two-factor sign-in first")
        async with transaction(self.session):
            passed = await self.checkAppCode(context.userId, code)
            if passed:
                await self.sessions.markStepUp(context.sessionId)
            ended = False if passed else await self.sessions.recordMfaFailure(context.sessionId)
        if not passed:
            raise tooManyCodes() if ended else wrongCode()

    # A new batch of recovery codes; the unused old ones stop working.
    async def newRecoveryCodes(self, context: AuthContext) -> RecoveryCodesOut:
        if not context.mfaEnabled:
            raise ConflictError("Turn on two-factor sign-in first")
        async with transaction(self.session):
            codes = await self.replaceRecoveryCodes(context.userId)
            await self.audit.record(
                context.actor(), mfaEntry(ACTION_RECOVERY_CODES, context.userId)
            )
        return codes

    # An admin turns off a user's 2FA (lost phone): the secret and recovery
    # codes are deleted, the user is signed out everywhere and emailed. Raises
    # Forbidden for one's own account and ResourceNotFound for an unknown user.
    async def resetForUser(self, actor: Actor, userId: int) -> None:
        if actor.userId == userId:
            raise Forbidden("Another admin must reset your two-factor sign-in")
        async with transaction(self.session):
            user = await self.users.lockAccount(userId)
            await self.mfa.deleteForUser(userId)
            await self.sessions.endAll(userId, None)
            auditId = await self.audit.record(actor, mfaEntry(ACTION_MFA_RESET, userId))
            alert = SecurityAlert(
                template=TEMPLATE_MFA_RESET,
                subject=SUBJECT_MFA_RESET,
                auditId=auditId,
                details={"email": user.email, "at": formatRfc3339(nowUtc())},
            )
            await self.notify.queueSecurityAlert(recipientOf(user), alert)

    # An app code or a recovery code, for a session waiting for its second step.
    async def checkSecondFactor(self, context: AuthContext, body: MfaVerifyIn) -> CodeCheck:
        if body.code is not None:
            return CodeCheck(passed=await self.checkAppCode(context.userId, body.code))
        used = await self.mfa.useRecoveryCode(
            context.userId, self.tools.recovery.hash(body.recoveryCode or ""), nowUtc()
        )
        if used:
            await self.audit.record(
                context.actor(), mfaEntry(ACTION_RECOVERY_CODE_USED, context.userId)
            )
        return CodeCheck(passed=used, usedRecoveryCode=used)

    async def checkAppCode(self, userId: int, code: str) -> bool:
        row = await self.mfa.getForUser(userId)
        if row is None or row.enabledAt is None:
            return False
        return await self.claimCode(row, code)

    # Whether the code matches the secret and its time step wasn't used before.
    async def claimCode(self, row: UserMfa, code: str) -> bool:
        now = nowUtc()
        secret = self.tools.box.open(row.secretEncrypted).decode()
        step = self.tools.totp.matchStep(secret, code, now)
        return step is not None and await self.mfa.claimStep(row.userId, step, now)

    async def replaceRecoveryCodes(self, userId: int) -> RecoveryCodesOut:
        codes = self.tools.recovery.generate(RECOVERY_CODE_COUNT)
        hashes = [self.tools.recovery.hash(code) for code in codes]
        await self.mfa.replaceRecoveryCodes(userId, hashes, nowUtc())
        return RecoveryCodesOut(codes=codes)


def mfaEntry(action: str, userId: int) -> AuditEntry:
    summary = MFA_AUDIT_SUMMARIES[action]
    return AuditEntry(action=action, entityType=AuditEntity.USER, entityId=userId, summary=summary)


def wrongCode() -> ValidationError:
    reason = "That code is not right"
    return ValidationError(reason, data={"errors": [{"field": "code", "reason": reason}]})


def tooManyCodes() -> Unauthorized:
    return Unauthorized("Too many wrong codes. Sign in again")
