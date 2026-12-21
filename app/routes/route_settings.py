# The admin's Settings screen: every setting with its rule, and saving changes
# (which needs a fresh 2FA code).

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require, requireStepUp
from app.dependencies.deps_common import getSettingsService
from app.schemas.schema_settings import SettingsOut, SettingsUpdateIn
from app.services.service_settings import SettingsServiceInf

router = APIRouter(tags=["settings"])

SettingsService = Annotated[SettingsServiceInf, Depends(getSettingsService)]
ManageSettingsStepUp = Annotated[AuthContext, Depends(requireStepUp(Permission.MANAGE_SETTINGS))]


@router.get("/settings", dependencies=[Depends(require(Permission.MANAGE_SETTINGS))])
async def listSettings(service: SettingsService) -> RestResponse[SettingsOut]:
    return sendSuccessResponse(await service.listSettings())


# Change one or more settings at once; returns every setting as now saved.
@router.patch("/settings")
async def updateSettings(
    body: SettingsUpdateIn, context: ManageSettingsStepUp, service: SettingsService
) -> RestResponse[SettingsOut]:
    return sendSuccessResponse(await service.updateSettings(context.actor(), body.values))
