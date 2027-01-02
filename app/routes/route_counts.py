# Stock checks. Staff with SCAN_COUNTS see counts and their results, and
# start, scan and close one; approving the fixes, recounting and cancelling
# need MANAGE_COUNTS. Viewers see no counts. Fixed paths are declared before
# /stock-counts/{countId}.

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.constants.const_counts import (
    COUNT_LOCATION_MAX_LENGTH,
    COUNT_RECENT_SCANS,
    COUNT_RECENT_SCANS_MAX,
    COUNT_SCOPE_TEXT_MAX_LENGTH,
    CountResultFilter,
    CountStatus,
)
from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_counts import (
    getCountApprovalService,
    getCountChangeService,
    getCountScanService,
    getCountService,
)
from app.schemas.schema_counts import (
    CountApproveIn,
    CountCancelIn,
    CountCloseIn,
    CountCreateIn,
    CountCurrentOut,
    CountDetailOut,
    CountExpectedOut,
    CountPageOut,
    CountPageQuery,
    CountRecountIn,
    CountResultPageOut,
    CountResultQuery,
    CountScanIn,
    CountScanResultOut,
    CountScopeIn,
    CountScopeOptionsOut,
    MyCountScansOut,
)
from app.services.service_count_approval import CountApprovalServiceInf
from app.services.service_count_changes import CountChangeServiceInf
from app.services.service_count_scans import CountScanServiceInf, MyScansQuery
from app.services.service_counts import CountChange, CountServiceInf

router = APIRouter(prefix="/stock-counts", tags=["counts"])

CountService = Annotated[CountServiceInf, Depends(getCountService)]
ChangeService = Annotated[CountChangeServiceInf, Depends(getCountChangeService)]
ScanService = Annotated[CountScanServiceInf, Depends(getCountScanService)]
ApprovalService = Annotated[CountApprovalServiceInf, Depends(getCountApprovalService)]
Params = Annotated[PageParams, Depends(pageParams)]
Counter = Annotated[AuthContext, Depends(require(Permission.SCAN_COUNTS))]
Manager = Annotated[AuthContext, Depends(require(Permission.MANAGE_COUNTS))]
CountsRolls = [Depends(require(Permission.SCAN_COUNTS))]
Location = Annotated[str | None, Query(max_length=COUNT_LOCATION_MAX_LENGTH)]
Text = Annotated[str | None, Query(max_length=COUNT_SCOPE_TEXT_MAX_LENGTH)]
Number = Annotated[Decimal | None, Query(gt=0)]
RecentLimit = Annotated[int, Query(ge=1, le=COUNT_RECENT_SCANS_MAX)]


# The bays rolls in stock sit in (scope suggestions and the phone's bay picker).
@router.get("/scope-options", dependencies=CountsRolls)
async def getScopeOptions(service: CountService) -> RestResponse[CountScopeOptionsOut]:
    return sendSuccessResponse(await service.scopeOptions())


# How many rolls in stock a scope covers now.
@router.get("/expected", dependencies=CountsRolls)
async def countExpected(
    service: CountService,
    location: Location = None,
    film: Text = None,
    treatment: Text = None,
    micron: Number = None,
    widthMm: Number = None,
) -> RestResponse[CountExpectedOut]:
    scope = CountScopeIn(
        location=location, film=film, treatment=treatment, micron=micron, widthMm=widthMm
    )
    return sendSuccessResponse(await service.expected(scope))


# The open count, for the phone's Count tab.
@router.get("/current")
async def getCurrentCount(context: Counter, service: CountService) -> RestResponse[CountCurrentOut]:
    return sendSuccessResponse(await service.current(context))


# A page of counts, newest first.
@router.get("", dependencies=CountsRolls)
async def listCounts(
    service: CountService, params: Params, status: CountStatus | None = None
) -> RestResponse[CountPageOut]:
    return sendSuccessResponse(await service.listCounts(CountPageQuery(status, params)))


# Start a count (one may be open at a time). Safe to retry with the same clientRequestId.
@router.post("")
async def startCount(
    body: CountCreateIn, context: Counter, service: ChangeService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.startCount(context, body))


# One count: its scope, counters, totals and what the caller may do.
@router.get("/{countId}")
async def getCount(
    countId: int, context: Counter, service: CountService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.getCount(context, countId))


# Count one roll. Safe to retry with the same clientScanId.
@router.post("/{countId}/scans")
async def scanCountRoll(
    countId: int, body: CountScanIn, context: Counter, service: ScanService
) -> RestResponse[CountScanResultOut]:
    return sendSuccessResponse(await service.scan(context, CountChange(countId, body)))


# The caller's own recent scans in this count, newest first.
@router.get("/{countId}/my-scans")
async def listMyScans(
    countId: int, context: Counter, service: ScanService, limit: RecentLimit = COUNT_RECENT_SCANS
) -> RestResponse[MyCountScansOut]:
    return sendSuccessResponse(await service.myScans(context, MyScansQuery(countId, limit)))


# Stop counting: the variance is worked out and frozen, waiting for approval.
@router.post("/{countId}/close")
async def closeCount(
    countId: int, body: CountCloseIn, context: Counter, service: ChangeService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.close(context, CountChange(countId, body)))


# A page of results (every difference by default), with the totals.
@router.get("/{countId}/results", dependencies=CountsRolls)
async def listCountResults(
    countId: int,
    service: CountService,
    params: Params,
    result: CountResultFilter = CountResultFilter.DIFFERENCES,
) -> RestResponse[CountResultPageOut]:
    return sendSuccessResponse(await service.results(CountResultQuery(countId, result, params)))


# Every difference, as a workbook.
@router.get("/{countId}/results.xlsx", dependencies=CountsRolls)
async def downloadCountResults(countId: int, service: CountService) -> StreamingResponse:
    return sendStreamResponse(await service.resultsSheet(countId))


# Approve the fixes: rolls are marked missing, written off, restored or moved.
@router.post("/{countId}/approve")
async def approveCount(
    countId: int, body: CountApproveIn, context: Manager, service: ApprovalService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.approve(context, CountChange(countId, body)))


# Count the chosen rows' rolls again, in a new count.
@router.post("/{countId}/recount")
async def recountRolls(
    countId: int, body: CountRecountIn, context: Manager, service: ChangeService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.recount(context, CountChange(countId, body)))


# Cancel the count: nothing in stock changes.
@router.post("/{countId}/cancel")
async def cancelCount(
    countId: int, body: CountCancelIn, context: Manager, service: ChangeService
) -> RestResponse[CountDetailOut]:
    return sendSuccessResponse(await service.cancel(context, CountChange(countId, body)))
