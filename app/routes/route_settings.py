# The admin's Settings screen: every setting with its rule, saving changes and
# the logo printed on offers (changes need a fresh 2FA code).

from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendFileResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require, requireStepUp
from app.dependencies.deps_common import getSettingsService
from app.dependencies.deps_offers import getLetterheadService
from app.schemas.schema_offers import LetterheadStateOut
from app.schemas.schema_settings import SettingsOut, SettingsUpdateIn
from app.services.service_letterhead import LetterheadServiceInf
from app.services.service_settings import SettingsServiceInf
from app.services.service_uploads import UploadedFile

router = APIRouter(tags=["settings"])

SettingsService = Annotated[SettingsServiceInf, Depends(getSettingsService)]
LetterheadService = Annotated[LetterheadServiceInf, Depends(getLetterheadService)]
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


# Whether offers can be issued (company name and GSTIN filled in) and whether
# a logo is uploaded.
@router.get("/settings/letterhead", dependencies=[Depends(require(Permission.MANAGE_SETTINGS))])
async def getLetterhead(service: LetterheadService) -> RestResponse[LetterheadStateOut]:
    return sendSuccessResponse(await service.state())


# The logo printed on offers (404 when there is none).
@router.get("/settings/logo", dependencies=[Depends(require(Permission.MANAGE_SETTINGS))])
async def downloadLogo(service: LetterheadService) -> Response:
    return sendFileResponse(await service.logo())


# Upload the logo printed on offers: a PNG or JPEG of at most 512 KB.
@router.put("/settings/logo")
async def uploadLogo(
    file: Annotated[UploadFile, File()],
    context: ManageSettingsStepUp,
    service: LetterheadService,
) -> RestResponse[LetterheadStateOut]:
    upload = UploadedFile(name=file.filename, source=file.file)
    return sendSuccessResponse(await service.saveLogo(context.actor(), upload))


@router.delete("/settings/logo")
async def deleteLogo(
    context: ManageSettingsStepUp, service: LetterheadService
) -> RestResponse[LetterheadStateOut]:
    return sendSuccessResponse(await service.deleteLogo(context.actor()))
