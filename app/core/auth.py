# What a signed-in request knows about its caller, which stage of signing in
# its session is at, and the session cookie. The lookup itself lives in
# AuthService; dependencies/deps_auth.py turns it into route dependencies.

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fastapi import Request, Response

from app.constants.const_auth import SESSION_COOKIE_PATH, MfaMode
from app.core.config import Settings
from app.core.errors.http import Forbidden
from app.core.permissions import Permission, Role, hasPermission


# How far a session has got. Only FULL reaches the business API; the other
# stages reach just what is needed to finish signing in.
class SessionStage(StrEnum):
    MFA_PENDING = "mfaPending"
    MFA_SETUP_REQUIRED = "mfaSetupRequired"
    CREDENTIAL_CHANGE_REQUIRED = "passwordChangeRequired"
    FULL = "full"


@dataclass(frozen=True)
class AuthContext:
    sessionId: int
    userId: int
    email: str
    fullName: str
    role: Role
    stage: SessionStage
    mfaEnabled: bool
    mfaVerifiedAt: datetime | None
    ip: str | None
    mfaMode: MfaMode

    def can(self, permission: Permission) -> bool:
        return hasPermission(self.role, permission)

    def actor(self) -> "Actor":
        return Actor(userId=self.userId, ip=self.ip)


# Where a request came from.
@dataclass(frozen=True)
class ClientInfo:
    ip: str | None
    userAgent: str | None


# Who did an action, for the audit log: a user, or the system (userId None).
@dataclass(frozen=True)
class Actor:
    userId: int | None
    ip: str | None


# Scheduled jobs act as the system.
SYSTEM_ACTOR = Actor(userId=None, ip=None)


# The facts about a session and its user that decide its stage.
@dataclass(frozen=True)
class StageFacts:
    mfaState: str
    role: Role
    mfaEnabled: bool
    mustChangePassword: bool
    mfaMode: MfaMode


# Pending 2FA first (unless 2FA is off), then a user who must set 2FA up and
# hasn't, then a forced password change.
def stageOf(facts: StageFacts) -> SessionStage:
    if facts.mfaState == "pending" and facts.mfaMode != MfaMode.OFF:
        return SessionStage.MFA_PENDING
    if mustSetUpMfa(facts.mfaMode, facts.role) and not facts.mfaEnabled:
        return SessionStage.MFA_SETUP_REQUIRED
    if facts.mustChangePassword:
        return SessionStage.CREDENTIAL_CHANGE_REQUIRED
    return SessionStage.FULL


def mustSetUpMfa(mode: MfaMode, role: Role) -> bool:
    return mode == MfaMode.EVERYONE or (mode == MfaMode.ADMINS and role == Role.ADMIN)


# A 2FA code is asked for (at sign-in and before risky actions) only from a
# user who set 2FA up, and never while 2FA is off.
def asksForCode(mode: MfaMode, mfaEnabled: bool) -> bool:
    return mfaEnabled and mode != MfaMode.OFF


# Raises Forbidden (data.stage tells the screen where to go) when the session
# hasn't reached one of the allowed stages.
def ensureStage(context: AuthContext, allowed: frozenset[SessionStage]) -> None:
    if context.stage not in allowed:
        raise Forbidden("Finish signing in first", data={"stage": context.stage.value})


def ensurePermission(context: AuthContext, permission: Permission) -> None:
    if not context.can(permission):
        raise Forbidden()


# The caller's IP. Uvicorn runs with --proxy-headers behind Caddy, so this is
# the client address Caddy saw (Caddy itself trusts Cloudflare's header on-prem).
def clientIp(request: Request) -> str | None:
    return request.client.host if request.client else None


def clientInfo(request: Request) -> ClientInfo:
    return ClientInfo(ip=clientIp(request), userAgent=request.headers.get("user-agent"))


class SessionCookie:
    def __init__(self, settings: Settings) -> None:
        self.name = settings.sessionCookieName
        self.secure = settings.sessionCookieSecure
        self.maxAgeSeconds = settings.sessionMaxDays * 24 * 60 * 60

    def read(self, request: Request) -> str | None:
        return request.cookies.get(self.name)

    # HttpOnly (scripts can't read it), SameSite=Lax, Secure outside local http.
    def write(self, response: Response, token: str) -> None:
        response.set_cookie(
            self.name,
            token,
            max_age=self.maxAgeSeconds,
            path=SESSION_COOKIE_PATH,
            secure=self.secure,
            httponly=True,
            samesite="lax",
        )

    def clear(self, response: Response) -> None:
        response.delete_cookie(
            self.name, path=SESSION_COOKIE_PATH, secure=self.secure, httponly=True, samesite="lax"
        )
