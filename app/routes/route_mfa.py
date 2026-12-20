# Two-factor sign-in: setup, the second step of signing in, step-up and
# recovery codes. An admin's reset of someone else's 2FA is in route_users.

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.auth import AuthContext, SessionCookie, SessionStage
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import allowStages, require, requireStepUp
from app.dependencies.deps_common import getSessionCookie
from app.dependencies.deps_mfa import getMfaService
from app.schemas.schema_auth import MfaCodeIn, MfaSetupOut, MfaVerifyIn, RecoveryCodesOut
from app.services.service_mfa import MfaServiceInf

router = APIRouter(prefix="/auth/2fa", tags=["2fa"])

MfaService = Annotated[MfaServiceInf, Depends(getMfaService)]
Cookie = Annotated[SessionCookie, Depends(getSessionCookie)]
SetupStages = Annotated[
    AuthContext, Depends(allowStages(SessionStage.MFA_SETUP_REQUIRED, SessionStage.FULL))
]
PendingStage = Annotated[AuthContext, Depends(allowStages(SessionStage.MFA_PENDING))]


# A new secret for the authenticator app, as text and as an otpauth:// link for a QR code.
@router.post("/setup")
async def setup(context: SetupStages, service: MfaService) -> RestResponse[MfaSetupOut]:
    return sendSuccessResponse(await service.setup(context))


# Turn 2FA on with a first code. Returns the recovery codes (shown once) and
# renews the session cookie.
@router.post("/enable")
async def enable(
    body: MfaCodeIn, context: SetupStages, response: Response, service: MfaService, cookie: Cookie
) -> RestResponse[RecoveryCodesOut]:
    enabled = await service.enable(context, body.code)
    cookie.write(response, enabled.token)
    return sendSuccessResponse(enabled.codes)


# The second step of signing in, with an app code or a recovery code. Renews
# the session cookie; GET /auth/me then tells the next stage.
@router.post("/verify")
async def verify(
    body: MfaVerifyIn,
    context: PendingStage,
    response: Response,
    service: MfaService,
    cookie: Cookie,
) -> RestResponse[None]:
    cookie.write(response, await service.verify(context, body))
    return sendSuccessResponse()


# A fresh code before a risky action (after a STEP_UP_REQUIRED answer).
@router.post("/step-up")
async def stepUp(
    body: MfaCodeIn,
    context: Annotated[AuthContext, Depends(require(Permission.MANAGE_OWN_ACCOUNT))],
    service: MfaService,
) -> RestResponse[None]:
    await service.stepUp(context, body.code)
    return sendSuccessResponse()


# New recovery codes (shown once); the unused old ones stop working.
@router.post("/recovery-codes")
async def newRecoveryCodes(
    context: Annotated[AuthContext, Depends(requireStepUp(Permission.MANAGE_OWN_ACCOUNT))],
    service: MfaService,
) -> RestResponse[RecoveryCodesOut]:
    return sendSuccessResponse(await service.newRecoveryCodes(context))
