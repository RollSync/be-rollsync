# Reports and Excel downloads (VIEW_STOCK): the master list, closing stock as
# on a date, and the dispatch and inward summaries of a period. Downloads are
# streamed as they are written, never built whole in memory.

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_reports import (
    closingQuery,
    getReportService,
    getStockReportService,
    periodQuery,
)
from app.dependencies.deps_rolls import Filters, Order
from app.schemas.schema_reports import (
    ClosingStockOut,
    ClosingStockQuery,
    PeriodQuery,
    PeriodSummaryOut,
)
from app.services.service_reports import MasterExport, ReportServiceInf
from app.services.service_stock_reports import StockReportServiceInf

router = APIRouter(prefix="/reports", tags=["reports"])

ReportService = Annotated[ReportServiceInf, Depends(getReportService)]
StockReports = Annotated[StockReportServiceInf, Depends(getStockReportService)]


# Every roll matching the Inventory filters, in the list's order, no row limit.
@router.get("/master.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadMaster(
    service: ReportService, filters: Filters, order: Order
) -> StreamingResponse:
    request = MasterExport(filters=filters, order=order)
    return sendStreamResponse(await service.masterWorkbook(request))


# Closing stock as on a date, grouped by spec, film or supplier.
@router.get("/closing-stock", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def getClosingStock(
    service: StockReports, query: Annotated[ClosingStockQuery, Depends(closingQuery)]
) -> RestResponse[ClosingStockOut]:
    return sendSuccessResponse(await service.closingStock(query))


@router.get("/closing-stock.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadClosingStock(
    service: StockReports, query: Annotated[ClosingStockQuery, Depends(closingQuery)]
) -> StreamingResponse:
    return sendStreamResponse(await service.closingWorkbook(query))


# Dispatches of a period, by customer, film or spec.
@router.get("/dispatches", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def getDispatchSummary(
    service: StockReports, query: Annotated[PeriodQuery, Depends(periodQuery)]
) -> RestResponse[PeriodSummaryOut]:
    return sendSuccessResponse(await service.dispatchSummary(query))


@router.get("/dispatches.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadDispatchSummary(
    service: StockReports, query: Annotated[PeriodQuery, Depends(periodQuery)]
) -> StreamingResponse:
    return sendStreamResponse(await service.dispatchWorkbook(query))


# Inwards of a period, by supplier, film or spec.
@router.get("/inwards", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def getInwardSummary(
    service: StockReports, query: Annotated[PeriodQuery, Depends(periodQuery)]
) -> RestResponse[PeriodSummaryOut]:
    return sendSuccessResponse(await service.inwardSummary(query))


@router.get("/inwards.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadInwardSummary(
    service: StockReports, query: Annotated[PeriodQuery, Depends(periodQuery)]
) -> StreamingResponse:
    return sendStreamResponse(await service.inwardWorkbook(query))
