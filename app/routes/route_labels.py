# Roll labels (PRINT_LABELS): the sizes offered and a PDF with one label per
# page, sized for a thermal label printer.

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.permissions import Permission
from app.core.response.factory import sendFileResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_labels import getLabelService
from app.schemas.schema_labels import LabelPrintIn, LabelRulesOut
from app.services.service_labels import LabelServiceInf

router = APIRouter(prefix="/labels", tags=["labels"])

LabelService = Annotated[LabelServiceInf, Depends(getLabelService)]
PrintLabels = [Depends(require(Permission.PRINT_LABELS))]


# The label sizes in Settings (the first is the default) and the limits of one PDF.
@router.get("/rules", dependencies=PrintLabels)
async def getLabelRules(service: LabelService) -> RestResponse[LabelRulesOut]:
    return sendSuccessResponse(await service.rules())


# A PDF of the rolls' labels, in the order given, each repeated `copies` times.
@router.post("/pdf", dependencies=PrintLabels)
async def printLabels(body: LabelPrintIn, service: LabelService) -> Response:
    return sendFileResponse(await service.pdf(body))
