# Offers: priced quotations of available rolls, issued as a frozen PDF and a
# PNG for WhatsApp. Offers show prices, so reading them needs VIEW_PRICES;
# drafting, issuing, sending and cancelling need MANAGE_OFFERS. The stock
# sheet (no prices) needs VIEW_STOCK. Fixed paths are declared before
# /offers/{offerId}.

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse

from app.constants.const_offers import StockSheetView
from app.core.auth import AuthContext
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendFileResponse, sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_offers import (
    CandidateQueryValue,
    OfferFilterValues,
    StockFilterValues,
    getOfferChangeService,
    getOfferDocumentService,
    getOfferService,
    getStockSheetService,
)
from app.schemas.schema_offers import (
    OfferCancelIn,
    OfferCandidatePageOut,
    OfferCreateIn,
    OfferDetailOut,
    OfferFilterOptionsOut,
    OfferIssueIn,
    OfferPageOut,
    OfferPageQuery,
    OfferRulesOut,
    OfferSendIn,
    OfferUpdateIn,
    StockSheetOut,
)
from app.services.service_offer_changes import (
    OfferCancel,
    OfferChangeServiceInf,
    OfferIssue,
    OfferSend,
    OfferUpdate,
)
from app.services.service_offer_documents import OfferDocumentServiceInf
from app.services.service_offers import OfferServiceInf
from app.services.service_stock_sheet import StockSheetServiceInf

router = APIRouter(prefix="/offers", tags=["offers"])

OfferService = Annotated[OfferServiceInf, Depends(getOfferService)]
ChangeService = Annotated[OfferChangeServiceInf, Depends(getOfferChangeService)]
DocumentService = Annotated[OfferDocumentServiceInf, Depends(getOfferDocumentService)]
StockSheetService = Annotated[StockSheetServiceInf, Depends(getStockSheetService)]
Params = Annotated[PageParams, Depends(pageParams)]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_PRICES))]
Manager = Annotated[AuthContext, Depends(require(Permission.MANAGE_OFFERS))]
ViewPrices = [Depends(require(Permission.VIEW_PRICES))]
ManageOffers = [Depends(require(Permission.MANAGE_OFFERS))]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]


# What the New offer form follows: validity, GST, terms, letterhead readiness.
@router.get("/rules")
async def getOfferRules(context: Viewer, service: OfferService) -> RestResponse[OfferRulesOut]:
    return sendSuccessResponse(await service.rules(context))


# A page of available rolls matching the stock filters, each with the price
# it would get for this customer today.
@router.get("/candidates", dependencies=ManageOffers)
async def listOfferCandidates(
    query: CandidateQueryValue, service: OfferService
) -> RestResponse[OfferCandidatePageOut]:
    return sendSuccessResponse(await service.candidates(query))


# Available rolls matching the stock filters, one line per spec.
@router.get("/stock-sheet", dependencies=ViewStock)
async def getStockSheet(
    filters: StockFilterValues, service: StockSheetService
) -> RestResponse[StockSheetOut]:
    return sendSuccessResponse(await service.summary(filters))


# The stock sheet as Excel: one line per spec, or one per roll.
@router.get("/stock-sheet.xlsx", dependencies=ViewStock)
async def downloadStockSheet(
    filters: StockFilterValues,
    service: StockSheetService,
    view: StockSheetView = StockSheetView.SUMMARY,
) -> StreamingResponse:
    return sendStreamResponse(await service.workbook(filters, view))


# A page of offers, newest first.
@router.get("", dependencies=ViewPrices)
async def listOffers(
    service: OfferService, filters: OfferFilterValues, params: Params
) -> RestResponse[OfferPageOut]:
    return sendSuccessResponse(await service.listOffers(OfferPageQuery(filters, params)))


# The customers and creators the filter dropdowns can offer.
@router.get("/filter-options", dependencies=ViewPrices)
async def getOfferFilterOptions(service: OfferService) -> RestResponse[OfferFilterOptionsOut]:
    return sendSuccessResponse(await service.filterOptions())


# Save a draft offer. Safe to retry with the same clientRequestId.
@router.post("")
async def createOffer(
    body: OfferCreateIn, context: Manager, service: ChangeService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.createDraft(context, body))


# One offer, its lines, totals and what the caller may do.
@router.get("/{offerId}")
async def getOffer(
    offerId: int, context: Viewer, service: OfferService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.getOffer(context, offerId))


# Replace a draft's customer, validity, terms and lines.
@router.put("/{offerId}")
async def updateOffer(
    offerId: int, body: OfferUpdateIn, context: Manager, service: ChangeService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.updateDraft(context, OfferUpdate(offerId, body)))


# The draft as its PDF would look now, marked DRAFT.
@router.get("/{offerId}/preview.pdf", dependencies=ManageOffers)
async def previewOffer(offerId: int, service: DocumentService) -> Response:
    return sendFileResponse(await service.preview(offerId))


# The issued PDF, exactly as it was issued.
@router.get("/{offerId}/pdf", dependencies=ViewPrices)
async def downloadOfferPdf(offerId: int, service: DocumentService) -> StreamingResponse:
    return sendStreamResponse(await service.pdf(offerId))


# The issued PNG, for WhatsApp.
@router.get("/{offerId}/image", dependencies=ViewPrices)
async def downloadOfferImage(offerId: int, service: DocumentService) -> StreamingResponse:
    return sendStreamResponse(await service.image(offerId))


# Issue the draft: rolls must still be available and the letterhead filled in.
# The PDF and image are made and frozen with the offer.
@router.post("/{offerId}/issue")
async def issueOffer(
    offerId: int, body: OfferIssueIn, context: Manager, service: ChangeService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.issue(context, OfferIssue(offerId, body)))


# Email the issued offer to the customer (or the address given).
@router.post("/{offerId}/send")
async def sendOffer(
    offerId: int, body: OfferSendIn, context: Manager, service: ChangeService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.send(context, OfferSend(offerId, body)))


@router.post("/{offerId}/cancel")
async def cancelOffer(
    offerId: int, body: OfferCancelIn, context: Manager, service: ChangeService
) -> RestResponse[OfferDetailOut]:
    return sendSuccessResponse(await service.cancel(context, OfferCancel(offerId, body)))
