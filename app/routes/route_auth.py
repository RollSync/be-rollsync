# Signing in and out, the signed-in user, one's own password and sessions.
# POST /auth/login is the one public route here.

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.core.auth import AuthContext, SessionCookie, SessionStage, clientInfo
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import (
    ANY_STAGE,
    AllowStages,
    getAuthService,
    loginRateLimit,
    require,
)
from app.dependencies.deps_common import getSessionCookie
from app.schemas.schema_auth import ChangePasswordIn, LoginIn, MeOut, RevokedOut, SessionList
from app.services.service_auth import AuthServiceInf, LoginRequest

router = APIRouter(prefix="/auth", tags=["auth"])

AuthService = Annotated[AuthServiceInf, Depends(getAuthService)]
Cookie = Annotated[SessionCookie, Depends(getSessionCookie)]
AnyStage = Annotated[AuthContext, Depends(AllowStages(ANY_STAGE))]
PasswordStages = Annotated[
    AuthContext,
    Depends(AllowStages(frozenset({SessionStage.FULL, SessionStage.CREDENTIAL_CHANGE_REQUIRED}))),
]
OwnAccount = Annotated[AuthContext, Depends(require(Permission.MANAGE_OWN_ACCOUNT))]


# Check the email and password; sets the session cookie. data.stage says what
# comes next (the 2FA code, 2FA setup, a password change, or nothing).
@router.post("/login", dependencies=[Depends(loginRateLimit)])
async def login(
    body: LoginIn, request: Request, response: Response, service: AuthService, cookie: Cookie
) -> RestResponse[MeOut]:
    signedIn = await service.login(LoginRequest(body=body, client=clientInfo(request)))
    cookie.write(response, signedIn.token)
    return sendSuccessResponse(signedIn.me)


@router.post("/logout")
async def logout(
    context: AnyStage, response: Response, service: AuthService, cookie: Cookie
) -> RestResponse[None]:
    await service.logout(context)
    cookie.clear(response)
    return sendSuccessResponse()


@router.get("/me")
async def me(context: AnyStage, service: AuthService) -> RestResponse[MeOut]:
    return sendSuccessResponse(service.me(context))


# Other sessions end; this one gets a new cookie.
@router.post("/change-password", dependencies=[Depends(loginRateLimit)])
async def changePassword(
    body: ChangePasswordIn,
    context: PasswordStages,
    response: Response,
    service: AuthService,
    cookie: Cookie,
) -> RestResponse[None]:
    cookie.write(response, await service.changePassword(context, body))
    return sendSuccessResponse()


@router.get("/sessions")
async def listSessions(context: OwnAccount, service: AuthService) -> RestResponse[SessionList]:
    return sendSuccessResponse(await service.listSessions(context))


@router.post("/sessions/revoke-others")
async def revokeOtherSessions(
    context: OwnAccount, service: AuthService
) -> RestResponse[RevokedOut]:
    return sendSuccessResponse(await service.revokeOtherSessions(context))


@router.post("/sessions/{sessionId}/revoke")
async def revokeSession(
    sessionId: int, context: OwnAccount, service: AuthService
) -> RestResponse[None]:
    await service.revokeSession(context, sessionId)
    return sendSuccessResponse()
