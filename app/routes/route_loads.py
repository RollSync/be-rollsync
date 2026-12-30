# Loading lists (scan to dispatch). Anyone who sees stock sees the lists;
# starting, planning, scanning, finishing, finalizing and abandoning one need
# SCAN_LOADS. Fixed paths are declared before /loads/{loadId}.

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.constants.const_loads import LOAD_SEARCH_MAX_LENGTH, LoadTab
from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_loads import (
    getLoadChangeService,
    getLoadFinalizer,
    getLoadScanService,
    getLoadService,
)
from app.schemas.schema_loads import (
    LoadAbandonIn,
    LoadCreateIn,
    LoadDetailOut,
    LoadEditIn,
    LoadFilters,
    LoadFinalizeIn,
    LoadFinishIn,
    LoadPageOut,
    LoadPageQuery,
    LoadPlanIn,
    LoadScanIn,
    LoadScanRemoveIn,
    LoadScanResultOut,
    ReadyHoldsOut,
    SwapCheckOut,
)
from app.services.service_load_changes import LoadChangeServiceInf, PlannedRoll
from app.services.service_load_finalize import LoadFinalizerInf
from app.services.service_load_scans import LoadScanServiceInf, ScanRemoval
from app.services.service_loads import LoadChange, LoadServiceInf

router = APIRouter(prefix="/loads", tags=["loads"])

LoadService = Annotated[LoadServiceInf, Depends(getLoadService)]
ChangeService = Annotated[LoadChangeServiceInf, Depends(getLoadChangeService)]
ScanService = Annotated[LoadScanServiceInf, Depends(getLoadScanService)]
Finalizer = Annotated[LoadFinalizerInf, Depends(getLoadFinalizer)]
Params = Annotated[PageParams, Depends(pageParams)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Loader = Annotated[AuthContext, Depends(require(Permission.SCAN_LOADS))]
Search = Annotated[str | None, Query(max_length=LOAD_SEARCH_MAX_LENGTH)]


# Active holds with rolls left that no list is loading yet, soonest ending first.
@router.get("/ready-holds", dependencies=[Depends(require(Permission.SCAN_LOADS))])
async def listReadyHolds(
    service: LoadService, search: Search = None
) -> RestResponse[ReadyHoldsOut]:
    return sendSuccessResponse(await service.readyHolds(search))


# A page of lists in the chosen tab, newest first, with the tab counts.
@router.get("", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def listLoads(
    service: LoadService, params: Params, tab: LoadTab = LoadTab.ACTIVE, search: Search = None
) -> RestResponse[LoadPageOut]:
    query = LoadPageQuery(filters=LoadFilters(tab=tab, search=search), params=params)
    return sendSuccessResponse(await service.listLoads(query))


# Start a list from a hold, or for a customer. Safe to retry with the same clientRequestId.
@router.post("")
async def createLoad(
    body: LoadCreateIn, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.createLoad(context, body))


# One list: its tally, the rolls still to load, every scan and what the caller may do.
@router.get("/{loadId}")
async def getLoad(
    loadId: int, context: Viewer, service: LoadService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.getLoad(context, loadId))


# Fill in or change the invoice details.
@router.patch("/{loadId}")
async def editLoad(
    loadId: int, body: LoadEditIn, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.editLoad(context, LoadChange(loadId, body)))


# Add available rolls to the list besides the hold's own.
@router.post("/{loadId}/rolls")
async def addPlannedRolls(
    loadId: int, body: LoadPlanIn, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.addPlanned(context, LoadChange(loadId, body)))


# Take a roll the office added off the list (not one already on the truck).
@router.delete("/{loadId}/rolls/{rollId}")
async def removePlannedRoll(
    loadId: int, rollId: int, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.removePlanned(context, PlannedRoll(loadId, rollId)))


# Scan a roll onto the truck. Answers SWAP_CHECK_REQUIRED (409, data: the swap
# check) for a same-spec roll in place of a held one. Safe to retry with the
# same clientScanId.
@router.post("/{loadId}/scans", responses={409: {"model": RestResponse[SwapCheckOut]}})
async def scanRoll(
    loadId: int, body: LoadScanIn, context: Loader, service: ScanService
) -> RestResponse[LoadScanResultOut]:
    return sendSuccessResponse(await service.scan(context, LoadChange(loadId, body)))


# Take a scanned roll off the truck again (scanned by mistake).
@router.post("/{loadId}/scans/{scanId}/remove")
async def removeScan(
    loadId: int, scanId: int, body: LoadScanRemoveIn, context: Loader, service: ScanService
) -> RestResponse[LoadDetailOut]:
    removal = ScanRemoval(loadId=loadId, scanId=scanId, body=body)
    return sendSuccessResponse(await service.removeScan(context, removal))


# The truck is loaded: no more scans; rolls left stay on hold.
@router.post("/{loadId}/finish")
async def finishLoad(
    loadId: int, body: LoadFinishIn, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.finish(context, LoadChange(loadId, body)))


# Turn the list into a dispatch against the invoice.
@router.post("/{loadId}/finalize")
async def finalizeLoad(
    loadId: int, body: LoadFinalizeIn, context: Loader, service: Finalizer
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.finalize(context, LoadChange(loadId, body)))


# Give the list up: its rolls are free again; nothing in stock changed.
@router.post("/{loadId}/abandon")
async def abandonLoad(
    loadId: int, body: LoadAbandonIn, context: Loader, service: ChangeService
) -> RestResponse[LoadDetailOut]:
    return sendSuccessResponse(await service.abandon(context, LoadChange(loadId, body)))
