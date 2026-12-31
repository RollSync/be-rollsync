# The Overview screen (design 02) for everyone signed in, and the "needs
# attention" list behind the bell, which shows each role only what it can act
# on.

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_overview import getAttentionService, getOverviewService
from app.schemas.schema_overview import AttentionOut, OverviewOut
from app.services.service_attention import AttentionServiceInf
from app.services.service_overview import OverviewServiceInf

router = APIRouter(prefix="/overview", tags=["overview"])

OverviewService = Annotated[OverviewServiceInf, Depends(getOverviewService)]
AttentionService = Annotated[AttentionServiceInf, Depends(getAttentionService)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]


# The cards and lists of the Overview, live.
@router.get("", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def getOverview(service: OverviewService) -> RestResponse[OverviewOut]:
    return sendSuccessResponse(await service.overview())


# What needs attention, for the caller's role.
@router.get("/attention")
async def getAttention(context: Viewer, service: AttentionService) -> RestResponse[AttentionOut]:
    return sendSuccessResponse(await service.attention(context))


# Available and on-hold stock per spec, as a workbook (Export summary).
@router.get("/summary.xlsx", dependencies=[Depends(require(Permission.VIEW_STOCK))])
async def downloadSummary(service: OverviewService) -> StreamingResponse:
    return sendStreamResponse(await service.summaryWorkbook())
