# Excel downloads (VIEW_STOCK). Each is streamed as it is read, never built
# whole in memory.

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_reports import getReportService
from app.dependencies.deps_rolls import Filters, Order
from app.services.service_reports import MasterExport, ReportServiceInf

router = APIRouter(prefix="/reports", tags=["reports"])

ReportService = Annotated[ReportServiceInf, Depends(getReportService)]


# Every roll matching the Inventory filters, in the list's order, no row limit.
@router.get("/master.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadMaster(
    service: ReportService, filters: Filters, order: Order
) -> StreamingResponse:
    request = MasterExport(filters=filters, order=order)
    return sendStreamResponse(await service.masterWorkbook(request))
