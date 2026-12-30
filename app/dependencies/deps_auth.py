# Who is calling, and whether they may: every non-public route depends on one
# AuthRule (require, requireStepUp or allowStages). A test walks the routes
# and fails when one has none, so a route can't be left open by mistake.

from typing import Annotated

from fastapi import Depends, Request

from app.constants.const_auth import UNKNOWN_CLIENT_IP
from app.core.auth import (
    AuthContext,
    SessionCookie,
    SessionStage,
    asksForCode,
    clientIp,
    ensurePermission,
    ensureStage,
)
from app.core.errors.domain import StepUpRequired
from app.core.errors.http import RateLimited
from app.core.permissions import Permission
from app.core.ratelimit import SlidingWindowLimiter
from app.dependencies.deps_common import (
    DbSession,
    getAuditService,
    getLoginLimiter,
    getNotifyService,
    getSessionCookie,
    getSessionService,
    getSettingsService,
)
from app.dependencies.deps_users import getUserService
from app.services.service_audit import AuditServiceInf
from app.services.service_auth import AuthService, AuthServiceDependencies, AuthServiceInf
from app.services.service_notify import NotifyServiceInf
from app.services.service_sessions import SessionServiceInf
from app.services.service_users import UserServiceInf

FULL_STAGE = frozenset({SessionStage.FULL})
ANY_STAGE = frozenset(SessionStage)


def getAuthService(
    session: DbSession,
    users: Annotated[UserServiceInf, Depends(getUserService)],
    sessions: Annotated[SessionServiceInf, Depends(getSessionService)],
    audit: Annotated[AuditServiceInf, Depends(getAuditService)],
    notify: Annotated[NotifyServiceInf, Depends(getNotifyService)],
) -> AuthServiceInf:
    return AuthService(
        AuthServiceDependencies(
            session=session,
            users=users,
            sessions=sessions,
            audit=audit,
            notify=notify,
            settings=getSettingsService(session),
        )
    )


# The caller's session, checked once per request. Raises Unauthorized.
async def currentAuth(
    request: Request,
    service: Annotated[AuthServiceInf, Depends(getAuthService)],
    cookie: Annotated[SessionCookie, Depends(getSessionCookie)],
) -> AuthContext:
    return await service.authenticate(cookie.read(request), clientIp(request))


CurrentAuth = Annotated[AuthContext, Depends(currentAuth)]


# Base of every route guard; the route test looks for these.
class AuthRule:
    pass


# The session must be at one of these stages (no permission needed): the
# routes that finish signing in.
class AllowStages(AuthRule):
    def __init__(self, stages: frozenset[SessionStage]) -> None:
        self.stages = stages

    async def __call__(self, context: CurrentAuth) -> AuthContext:
        ensureStage(context, self.stages)
        return context


# A fully signed-in caller whose role has the permission.
class Require(AuthRule):
    def __init__(self, permission: Permission) -> None:
        self.permission = permission

    async def __call__(self, context: CurrentAuth) -> AuthContext:
        ensureStage(context, FULL_STAGE)
        ensurePermission(context, self.permission)
        return context


# As Require, plus a 2FA code typed within the step-up window (risky actions)
# from a user who set 2FA up, while 2FA is on. Raises StepUpRequired; the
# client asks for a code and repeats the request.
class RequireStepUp(AuthRule):
    def __init__(self, permission: Permission) -> None:
        self.permission = permission

    async def __call__(
        self,
        context: CurrentAuth,
        sessions: Annotated[SessionServiceInf, Depends(getSessionService)],
    ) -> AuthContext:
        ensureStage(context, FULL_STAGE)
        ensurePermission(context, self.permission)
        if not asksForCode(context.mfaMode, context.mfaEnabled):
            return context
        if not await sessions.stepUpIsFresh(context.mfaVerifiedAt):
            raise StepUpRequired()
        return context


def allowStages(*stages: SessionStage) -> AllowStages:
    return AllowStages(frozenset(stages))


def require(permission: Permission) -> Require:
    return Require(permission)


def requireStepUp(permission: Permission) -> RequireStepUp:
    return RequireStepUp(permission)


# At most LOGIN_RATE_LIMIT password checks a minute from one address, before
# any database work. Raises RateLimited with the seconds to wait.
async def loginRateLimit(
    request: Request, limiter: Annotated[SlidingWindowLimiter, Depends(getLoginLimiter)]
) -> None:
    decision = limiter.hit(clientIp(request) or UNKNOWN_CLIENT_IP)
    if not decision.allowed:
        raise RateLimited(data={"retryAfterSeconds": decision.retryAfterSeconds})
