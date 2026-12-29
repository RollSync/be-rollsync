# The price list. Anyone who sees prices (VIEW_PRICES) sees it; adding,
# changing and removing a price needs MANAGE_PRICES and a fresh 2FA code.
# Fixed paths are declared before /prices/{priceId}.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require, requireStepUp
from app.dependencies.deps_prices import PriceFilterValues, getPriceService
from app.schemas.schema_prices import (
    PriceCreateIn,
    PriceFilterOptionsOut,
    PriceListOut,
    PriceOut,
    PriceRetireIn,
    PriceUpdateIn,
)
from app.services.service_prices import PriceRetire, PriceServiceInf, PriceUpdate

router = APIRouter(prefix="/prices", tags=["prices"])

PriceService = Annotated[PriceServiceInf, Depends(getPriceService)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_PRICES))]
Manager = Annotated[AuthContext, Depends(requireStepUp(Permission.MANAGE_PRICES))]
ViewPrices = [Depends(require(Permission.VIEW_PRICES))]


# The prices matching the filters, with the count per tab.
@router.get("")
async def listPrices(
    context: Viewer, service: PriceService, filters: PriceFilterValues
) -> RestResponse[PriceListOut]:
    return sendSuccessResponse(await service.listPrices(context, filters))


# The films and customers the filter dropdowns can offer.
@router.get("/filter-options", dependencies=ViewPrices)
async def getPriceFilterOptions(service: PriceService) -> RestResponse[PriceFilterOptionsOut]:
    return sendSuccessResponse(await service.filterOptions())


# Add a price. Raises a field error when it overlaps a price for the same
# customer and spec.
@router.post("")
async def createPrice(
    body: PriceCreateIn, context: Manager, service: PriceService
) -> RestResponse[PriceOut]:
    return sendSuccessResponse(await service.createPrice(context, body))


# Change a price's rate, dates or notes.
@router.patch("/{priceId}")
async def updatePrice(
    priceId: int, body: PriceUpdateIn, context: Manager, service: PriceService
) -> RestResponse[PriceOut]:
    return sendSuccessResponse(await service.updatePrice(context, PriceUpdate(priceId, body)))


# Remove a price (kept for the offers that used it, never listed again).
@router.post("/{priceId}/retire")
async def retirePrice(
    priceId: int, body: PriceRetireIn, context: Manager, service: PriceService
) -> RestResponse[PriceOut]:
    return sendSuccessResponse(await service.retirePrice(context, PriceRetire(priceId, body)))
