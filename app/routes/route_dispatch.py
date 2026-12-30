# Dispatch: rolls sent to a customer against an invoice. Anyone who sees stock
# sees the history and downloads its sheets; checking and confirming a
# dispatch needs DISPATCH (and OVERRIDE_HOLDS, checked by the service, for a
# roll held for another customer); cancelling and taking rolls back need
# CANCEL_DISPATCH; deciding a swap needs RESOLVE_SWAPS. Fixed paths are
# declared before /dispatches/{dispatchId}.

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.constants.const_dispatch import DISPATCH_SEARCH_MAX_LENGTH
from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_dispatch import (
    DispatchFilterValues,
    getDispatchChangeService,
    getDispatchService,
    getDispatchSheetService,
    getSwapReviewService,
)
from app.schemas.schema_dispatch import (
    DispatchCancelIn,
    DispatchCheckIn,
    DispatchCheckOut,
    DispatchCreateIn,
    DispatchDetailOut,
    DispatchDraftSheetIn,
    DispatchFilterOptionsOut,
    DispatchPageOut,
    DispatchPageQuery,
    DispatchReturnIn,
    SwapResolveIn,
    TransportersOut,
)
from app.services.service_dispatch_changes import (
    DispatchCancel,
    DispatchChangeServiceInf,
    DispatchReturn,
)
from app.services.service_dispatch_sheets import DispatchSheetServiceInf
from app.services.service_dispatches import DispatchServiceInf
from app.services.service_swaps import SwapDecision, SwapReviewServiceInf

router = APIRouter(prefix="/dispatches", tags=["dispatch"])

DispatchService = Annotated[DispatchServiceInf, Depends(getDispatchService)]
ChangeService = Annotated[DispatchChangeServiceInf, Depends(getDispatchChangeService)]
SheetService = Annotated[DispatchSheetServiceInf, Depends(getDispatchSheetService)]
SwapService = Annotated[SwapReviewServiceInf, Depends(getSwapReviewService)]
SwapResolver = Annotated[AuthContext, Depends(require(Permission.RESOLVE_SWAPS))]
Params = Annotated[PageParams, Depends(pageParams)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Dispatcher = Annotated[AuthContext, Depends(require(Permission.DISPATCH))]
Canceller = Annotated[AuthContext, Depends(require(Permission.CANCEL_DISPATCH))]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]
TransporterSearch = Annotated[str | None, Query(max_length=DISPATCH_SEARCH_MAX_LENGTH)]


# What the chosen rolls would go out as: weights, holds, problems, and this
# customer's same-spec held rolls left out.
@router.post("/check")
async def checkDispatch(
    body: DispatchCheckIn, context: Dispatcher, service: ChangeService
) -> RestResponse[DispatchCheckOut]:
    return sendSuccessResponse(await service.check(context, body))


# Dispatch rolls against an invoice. Safe to retry with the same clientRequestId.
@router.post("")
async def createDispatch(
    body: DispatchCreateIn, context: Dispatcher, service: ChangeService
) -> RestResponse[DispatchDetailOut]:
    return sendSuccessResponse(await service.createDispatch(context, body))


# The pre-dispatch sheet of rolls about to go, to check at the loading bay.
@router.post("/draft-sheet", dependencies=[Depends(require(Permission.DISPATCH))])
async def downloadDraftSheet(
    body: DispatchDraftSheetIn, service: SheetService
) -> StreamingResponse:
    return sendStreamResponse(await service.draftSheet(body))


# A page of dispatches, newest first, with the totals of completed ones.
@router.get("", dependencies=ViewStock)
async def listDispatches(
    service: DispatchService, filters: DispatchFilterValues, params: Params
) -> RestResponse[DispatchPageOut]:
    query = DispatchPageQuery(filters=filters, params=params)
    return sendSuccessResponse(await service.listDispatches(query))


# The customers the Customer dropdown can offer.
@router.get("/filter-options", dependencies=ViewStock)
async def getDispatchFilterOptions(
    service: DispatchService,
) -> RestResponse[DispatchFilterOptionsOut]:
    return sendSuccessResponse(await service.filterOptions())


# Transporters used before, for the form's suggestions.
@router.get("/transporters", dependencies=[Depends(require(Permission.DISPATCH))])
async def listTransporters(
    service: DispatchService, search: TransporterSearch = None
) -> RestResponse[TransportersOut]:
    return sendSuccessResponse(await service.transporters(search))


# Every dispatch matching the filters, one row per roll.
@router.get("/export.xlsx", dependencies=ViewStock)
async def exportDispatches(
    service: SheetService, filters: DispatchFilterValues
) -> StreamingResponse:
    return sendStreamResponse(await service.exportSheet(filters))


# One dispatch, its rolls and what the caller may do.
@router.get("/{dispatchId}")
async def getDispatch(
    dispatchId: int, context: Viewer, service: DispatchService
) -> RestResponse[DispatchDetailOut]:
    return sendSuccessResponse(await service.getDispatch(context, dispatchId))


# The dispatch sheet: invoice, transport and every roll that went.
@router.get("/{dispatchId}/sheet.xlsx", dependencies=ViewStock)
async def downloadDispatchSheet(dispatchId: int, service: SheetService) -> StreamingResponse:
    return sendStreamResponse(await service.dispatchSheet(dispatchId))


# Cancel the dispatch: every roll still out becomes available again.
@router.post("/{dispatchId}/cancel")
async def cancelDispatch(
    dispatchId: int, body: DispatchCancelIn, context: Canceller, service: ChangeService
) -> RestResponse[DispatchDetailOut]:
    return sendSuccessResponse(await service.cancel(context, DispatchCancel(dispatchId, body)))


# Take some rolls back from the customer; they become available.
@router.post("/{dispatchId}/returns")
async def returnDispatchRolls(
    dispatchId: int, body: DispatchReturnIn, context: Canceller, service: ChangeService
) -> RestResponse[DispatchDetailOut]:
    return sendSuccessResponse(await service.returnRolls(context, DispatchReturn(dispatchId, body)))


# Decide what really happened to a swap's held roll.
@router.post("/{dispatchId}/swaps/{swapId}/resolve")
async def resolveSwap(
    dispatchId: int, swapId: int, body: SwapResolveIn, context: SwapResolver, service: SwapService
) -> RestResponse[DispatchDetailOut]:
    decision = SwapDecision(dispatchId=dispatchId, swapId=swapId, body=body)
    return sendSuccessResponse(await service.resolve(context, decision))
