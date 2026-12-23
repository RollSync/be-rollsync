# My email alerts: the signed-in user's own choice of messages per kind and
# channel, and a test email to their own address.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_notify import getNotifyPrefsService
from app.schemas.schema_notify import NotifyPrefsOut, NotifyPrefsUpdateIn, TestEmailOut
from app.services.service_notify_prefs import NotifyPrefsServiceInf

router = APIRouter(prefix="/me/notifications", tags=["notifications"])

NotifyPrefsService = Annotated[NotifyPrefsServiceInf, Depends(getNotifyPrefsService)]
OwnAccount = Annotated[AuthContext, Depends(require(Permission.MANAGE_OWN_ACCOUNT))]


# The kinds of message this user can choose (admin-only kinds are left out for
# other roles), with their choice per channel and the global email settings.
@router.get("")
async def getNotificationPrefs(
    context: OwnAccount, service: NotifyPrefsService
) -> RestResponse[NotifyPrefsOut]:
    return sendSuccessResponse(await service.getPrefs(context))


# Change some choices; returns all of them as now saved. Urgent kinds can't be
# turned off by email.
@router.put("")
async def updateNotificationPrefs(
    body: NotifyPrefsUpdateIn, context: OwnAccount, service: NotifyPrefsService
) -> RestResponse[NotifyPrefsOut]:
    return sendSuccessResponse(await service.updatePrefs(context, body.choices))


# Queue a test email to the user's own address (at most one a minute).
@router.post("/test")
async def sendTestEmail(
    context: OwnAccount, service: NotifyPrefsService
) -> RestResponse[TestEmailOut]:
    return sendSuccessResponse(await service.sendTestEmail(context))
