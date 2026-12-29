# Packing: weighing a hold's rolls (or chosen rolls) on the warehouse scale
# before dispatch. Anyone who sees stock can see the screen and the sheet;
# saving weights needs PACK.

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_packing import PackingChoiceValue, getPackingService
from app.schemas.schema_packing import PackingOut, PackingWeightsIn
from app.services.service_packing import PackingServiceInf

router = APIRouter(prefix="/packing", tags=["packing"])

PackingService = Annotated[PackingServiceInf, Depends(getPackingService)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Packer = Annotated[AuthContext, Depends(require(Permission.PACK))]


# The rolls of a hold (?holdId=) or the chosen rolls (?rollId=1&rollId=2),
# with what the scale should read and the weights saved so far.
@router.get("")
async def getPacking(
    context: Viewer, service: PackingService, choice: PackingChoiceValue
) -> RestResponse[PackingOut]:
    return sendSuccessResponse(await service.packing(context, choice))


# Save scale weights, each at the version the screen read.
@router.post("/weights")
async def savePackingWeights(
    body: PackingWeightsIn, context: Packer, service: PackingService
) -> RestResponse[PackingOut]:
    return sendSuccessResponse(await service.saveWeights(context, body))


# The packing sheet of the same rolls, to print and fill in at the scale.
@router.get("/sheet.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadPackingSheet(
    service: PackingService, choice: PackingChoiceValue
) -> StreamingResponse:
    return sendStreamResponse(await service.sheet(choice))
