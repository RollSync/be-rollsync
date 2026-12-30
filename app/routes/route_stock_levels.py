# Low-stock levels (design 35). Everyone sees them with free stock now; only
# admins add, change or remove one (no 2FA prompt).

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_stock_levels import getStockLevelService
from app.schemas.schema_stock_levels import (
    StockLevelIn,
    StockLevelListOut,
    StockLevelOut,
    StockLevelUpdateIn,
)
from app.services.service_stock_levels import LevelChange, StockLevelServiceInf

router = APIRouter(prefix="/stock-levels", tags=["stock levels"])

LevelService = Annotated[StockLevelServiceInf, Depends(getStockLevelService)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
Manager = Annotated[AuthContext, Depends(require(Permission.MANAGE_STOCK_LEVELS))]


# Every active level with its free stock, low ones first.
@router.get("")
async def listLevels(context: Viewer, service: LevelService) -> RestResponse[StockLevelListOut]:
    return sendSuccessResponse(await service.listLevels(context))


@router.post("")
async def createLevel(
    body: StockLevelIn, context: Manager, service: LevelService
) -> RestResponse[StockLevelOut]:
    return sendSuccessResponse(await service.createLevel(context, body))


@router.patch("/{levelId}")
async def updateLevel(
    levelId: int, body: StockLevelUpdateIn, context: Manager, service: LevelService
) -> RestResponse[StockLevelOut]:
    return sendSuccessResponse(await service.updateLevel(context, LevelChange(levelId, body)))


# Stop watching a spec; its open low-stock alert closes.
@router.delete("/{levelId}")
async def deleteLevel(levelId: int, context: Manager, service: LevelService) -> RestResponse[None]:
    await service.deleteLevel(context, levelId)
    return sendSuccessResponse(None)
