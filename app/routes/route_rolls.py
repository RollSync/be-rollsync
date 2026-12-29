# Rolls: the Inventory list and its filter dropdowns, look-up by a scanned or
# typed number, roll details (VIEW_STOCK), edits (EDIT_ROLLS; a dispatched or
# written-off roll also needs EDIT_CLOSED_ROLLS, checked by the service), and
# write-off, restore and marking a missing roll found (WRITE_OFF). Fixed
# paths are declared before /rolls/{rollId}.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.constants.const_rolls import MovementType
from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_rolls import (
    Filters,
    LookupNumber,
    Order,
    getRollEditService,
    getRollService,
)
from app.schemas.schema_rolls import (
    RollDetailOut,
    RollFilterOptionsOut,
    RollMatchesOut,
    RollPageOut,
    RollPageQuery,
    RollRestoreIn,
    RollUpdateIn,
    RollWriteOffIn,
    WriteOffReasonsOut,
)
from app.services.service_roll_edits import (
    RollChange,
    RollEditServiceInf,
    RollRestore,
    RollWriteOff,
)
from app.services.service_rolls import RollServiceInf

router = APIRouter(prefix="/rolls", tags=["rolls"])

RollService = Annotated[RollServiceInf, Depends(getRollService)]
EditService = Annotated[RollEditServiceInf, Depends(getRollEditService)]
Params = Annotated[PageParams, Depends(pageParams)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Editor = Annotated[AuthContext, Depends(require(Permission.EDIT_ROLLS))]
WritesOff = Annotated[AuthContext, Depends(require(Permission.WRITE_OFF))]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]


# A page of rolls in the chosen tab, with every tab's count.
@router.get("", dependencies=ViewStock)
async def listRolls(
    service: RollService, filters: Filters, order: Order, params: Params
) -> RestResponse[RollPageOut]:
    query = RollPageQuery(filters=filters, order=order, params=params)
    return sendSuccessResponse(await service.listRolls(query))


# The values each filter dropdown can offer, given the other filters.
@router.get("/filter-options", dependencies=ViewStock)
async def getFilterOptions(
    service: RollService, filters: Filters
) -> RestResponse[RollFilterOptionsOut]:
    return sendSuccessResponse(await service.filterOptions(filters))


# The reasons to choose from when writing a roll off.
@router.get("/write-off-reasons", dependencies=[Depends(require(Permission.WRITE_OFF))])
async def getWriteOffReasons(service: EditService) -> RestResponse[WriteOffReasonsOut]:
    return sendSuccessResponse(await service.writeOffReasons())


# The rolls a scanned or typed number belongs to (case and spaces ignored).
# The number is a query value, so "/", "." and ".." in it reach the server as typed.
@router.get("/by-number", dependencies=ViewStock)
async def lookupRoll(number: LookupNumber, service: RollService) -> RestResponse[RollMatchesOut]:
    return sendSuccessResponse(await service.lookup(number))


# One roll with its delivery, history and what the caller may do with it.
@router.get("/{rollId}")
async def getRoll(
    rollId: int, context: Viewer, service: RollService
) -> RestResponse[RollDetailOut]:
    return sendSuccessResponse(await service.getRoll(context, rollId))


# Change some of the roll's values; send the version the form was opened with.
@router.patch("/{rollId}")
async def updateRoll(
    rollId: int, body: RollUpdateIn, context: Editor, service: EditService
) -> RestResponse[RollDetailOut]:
    change = RollChange(rollId=rollId, body=body)
    return sendSuccessResponse(await service.editRoll(context, change))


@router.post("/{rollId}/write-off")
async def writeOffRoll(
    rollId: int, body: RollWriteOffIn, context: WritesOff, service: EditService
) -> RestResponse[RollDetailOut]:
    request = RollWriteOff(rollId=rollId, body=body)
    return sendSuccessResponse(await service.writeOff(context, request))


# Bring a written-off roll back into stock.
@router.post("/{rollId}/restore")
async def restoreRoll(
    rollId: int, body: RollRestoreIn, context: WritesOff, service: EditService
) -> RestResponse[RollDetailOut]:
    request = RollRestore(rollId=rollId, body=body)
    return sendSuccessResponse(await service.restore(context, request))


# A missing roll turned up: it is available again.
@router.post("/{rollId}/found")
async def markRollFound(
    rollId: int, body: RollRestoreIn, context: WritesOff, service: EditService
) -> RestResponse[RollDetailOut]:
    request = RollRestore(rollId=rollId, body=body, move=MovementType.FOUND)
    return sendSuccessResponse(await service.restore(context, request))
