# Holds: rolls reserved for a customer. Anyone who sees stock sees holds
# (VIEW_STOCK); creating, adding rolls, releasing and editing notes need
# MANAGE_HOLDS; changing when a hold ends (longer than the default, or no
# expiry) needs EXTEND_HOLDS, checked by the service. Fixed paths are declared
# before /holds/{holdId}.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_holds import (
    HoldFilterValues,
    HoldOrderValues,
    getHoldChangeService,
    getHoldService,
)
from app.schemas.schema_holds import (
    HoldAddRollsIn,
    HoldCreateIn,
    HoldDetailOut,
    HoldFilterOptionsOut,
    HoldPageOut,
    HoldPageQuery,
    HoldReleaseIn,
    HoldRulesOut,
    HoldUpdateIn,
)
from app.services.service_hold_changes import (
    HoldChangeServiceInf,
    HoldRelease,
    HoldRollsAdd,
    HoldUpdate,
)
from app.services.service_holds import HoldServiceInf

router = APIRouter(prefix="/holds", tags=["holds"])

HoldService = Annotated[HoldServiceInf, Depends(getHoldService)]
ChangeService = Annotated[HoldChangeServiceInf, Depends(getHoldChangeService)]
Params = Annotated[PageParams, Depends(pageParams)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Manager = Annotated[AuthContext, Depends(require(Permission.MANAGE_HOLDS))]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]


# What the caller may choose on the New hold form, worked out now.
@router.get("/rules")
async def getHoldRules(context: Viewer, service: HoldService) -> RestResponse[HoldRulesOut]:
    return sendSuccessResponse(await service.rules(context))


# A page of holds in the chosen tab, with the tab counts and rolls on hold.
@router.get("", dependencies=ViewStock)
async def listHolds(
    service: HoldService, filters: HoldFilterValues, order: HoldOrderValues, params: Params
) -> RestResponse[HoldPageOut]:
    query = HoldPageQuery(filters=filters, order=order, params=params)
    return sendSuccessResponse(await service.listHolds(query))


# The customers and creators the dropdowns can offer on this tab.
@router.get("/filter-options", dependencies=ViewStock)
async def getHoldFilterOptions(
    service: HoldService, filters: HoldFilterValues
) -> RestResponse[HoldFilterOptionsOut]:
    return sendSuccessResponse(await service.filterOptions(filters))


# Hold available rolls for a customer. Safe to retry with the same clientRequestId.
@router.post("")
async def createHold(
    body: HoldCreateIn, context: Manager, service: ChangeService
) -> RestResponse[HoldDetailOut]:
    return sendSuccessResponse(await service.createHold(context, body))


# One hold, its rolls, the rolls that left it and what the caller may do.
@router.get("/{holdId}")
async def getHold(
    holdId: int, context: Viewer, service: HoldService
) -> RestResponse[HoldDetailOut]:
    return sendSuccessResponse(await service.getHold(context, holdId))


# Change when the hold ends (admins), its target dispatch date or notes.
@router.patch("/{holdId}")
async def updateHold(
    holdId: int, body: HoldUpdateIn, context: Manager, service: ChangeService
) -> RestResponse[HoldDetailOut]:
    return sendSuccessResponse(await service.updateHold(context, HoldUpdate(holdId, body)))


# Add available rolls to an active hold.
@router.post("/{holdId}/rolls")
async def addHoldRolls(
    holdId: int, body: HoldAddRollsIn, context: Manager, service: ChangeService
) -> RestResponse[HoldDetailOut]:
    return sendSuccessResponse(await service.addRolls(context, HoldRollsAdd(holdId, body)))


# Release some rolls, or all; the hold closes when none are left.
@router.post("/{holdId}/release")
async def releaseHold(
    holdId: int, body: HoldReleaseIn, context: Manager, service: ChangeService
) -> RestResponse[HoldDetailOut]:
    return sendSuccessResponse(await service.release(context, HoldRelease(holdId, body)))
