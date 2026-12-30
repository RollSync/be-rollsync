# Builders for offers, the stock sheet and the letterhead, and the filters
# read from the query string.

from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_offers import OFFER_SEARCH_MAX_LENGTH, OfferStatus
from app.constants.const_rolls import ROLL_FILTER_MAX_VALUES, ROLL_SEARCH_MAX_LENGTH, RollTab
from app.core.config import Settings
from app.core.pagination import PageParams, pageParams
from app.dependencies.deps_common import (
    AppSettings,
    DbSession,
    getAuditService,
    getNotifyService,
    getSettingsService,
)
from app.dependencies.deps_files import FileKit, KitDep, buildUploadService
from app.dependencies.deps_notify import TEMPLATES_PATH
from app.dependencies.deps_reports import buildWorkbookMaker
from app.dependencies.deps_rolls import ManyIds, ManyNumbers, ManyTexts, buildRollService
from app.pkg.templates.renderer import TemplateRenderer
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_masters import CustomerRepository
from app.repositories.repo_offers import OfferRepository
from app.repositories.repo_prices import PriceRepository
from app.repositories.repo_rolls import RollRepository
from app.repositories.repo_stock import StockRepository
from app.schemas.schema_offers import OfferFilters
from app.schemas.schema_rolls import RollFilters
from app.services.service_letterhead import (
    LetterheadService,
    LetterheadServiceDependencies,
    LetterheadServiceInf,
)
from app.services.service_offer_changes import (
    OfferChangeService,
    OfferChangeServiceDependencies,
    OfferChangeServiceInf,
)
from app.services.service_offer_documents import (
    OfferDocumentService,
    OfferDocumentServiceDependencies,
    OfferDocumentServiceInf,
    OfferRenderer,
)
from app.services.service_offer_expiry import (
    OfferExpiryService,
    OfferExpiryServiceDependencies,
    OfferExpiryServiceInf,
)
from app.services.service_offer_files import OfferFreezer
from app.services.service_offer_lines import OfferLinePricer, OfferLinePricerDependencies
from app.services.service_offers import (
    CandidateQuery,
    OfferService,
    OfferServiceDependencies,
    OfferServiceInf,
)
from app.services.service_stock_sheet import (
    StockSheetService,
    StockSheetServiceDependencies,
    StockSheetServiceInf,
)


def buildLetterheadService(session: AsyncSession, kit: FileKit) -> LetterheadServiceInf:
    return LetterheadService(
        LetterheadServiceDependencies(
            session=session,
            settings=getSettingsService(session),
            uploads=buildUploadService(kit),
            audit=getAuditService(session),
        )
    )


def getLetterheadService(session: DbSession, kit: KitDep) -> LetterheadServiceInf:
    return buildLetterheadService(session, kit)


def buildOfferPricer(session: AsyncSession) -> OfferLinePricer:
    return OfferLinePricer(
        OfferLinePricerDependencies(
            rolls=RollRepository(session),
            prices=PriceRepository(session),
            dispatchRolls=DispatchRollRepository(session),
        )
    )


def buildOfferService(session: AsyncSession, kit: FileKit) -> OfferServiceInf:
    return OfferService(
        OfferServiceDependencies(
            session=session,
            offers=OfferRepository(session),
            rolls=RollRepository(session),
            rollPages=buildRollService(session),
            customers=CustomerRepository(session),
            pricer=buildOfferPricer(session),
            prices=PriceRepository(session),
            settings=getSettingsService(session),
            letterhead=buildLetterheadService(session, kit),
            zone=ZoneInfo(kit.settings.timezone),
        )
    )


def getOfferService(session: DbSession, kit: KitDep) -> OfferServiceInf:
    return buildOfferService(session, kit)


def buildOfferRenderer(settings: Settings) -> OfferRenderer:
    return OfferRenderer(TemplateRenderer(TEMPLATES_PATH, {}), ZoneInfo(settings.timezone))


def getOfferDocumentService(session: DbSession, kit: KitDep) -> OfferDocumentServiceInf:
    return OfferDocumentService(
        OfferDocumentServiceDependencies(
            session=session,
            offers=OfferRepository(session),
            customers=CustomerRepository(session),
            renderer=buildOfferRenderer(kit.settings),
            letterhead=buildLetterheadService(session, kit),
            uploads=buildUploadService(kit),
        )
    )


def getOfferChangeService(session: DbSession, kit: KitDep) -> OfferChangeServiceInf:
    return OfferChangeService(
        OfferChangeServiceDependencies(
            session=session,
            offers=OfferRepository(session),
            customers=CustomerRepository(session),
            pricer=buildOfferPricer(session),
            reads=buildOfferService(session, kit),
            freezer=OfferFreezer(buildOfferRenderer(kit.settings), buildUploadService(kit)),
            letterhead=buildLetterheadService(session, kit),
            notify=getNotifyService(session, kit.settings),
            settings=getSettingsService(session),
            audit=getAuditService(session),
            zone=ZoneInfo(kit.settings.timezone),
        )
    )


def buildOfferExpiryService(session: AsyncSession, settings: Settings) -> OfferExpiryServiceInf:
    return OfferExpiryService(
        OfferExpiryServiceDependencies(
            session=session,
            offers=OfferRepository(session),
            audit=getAuditService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


def getStockSheetService(session: DbSession, settings: AppSettings) -> StockSheetServiceInf:
    return StockSheetService(
        StockSheetServiceDependencies(
            session=session,
            stock=StockRepository(session),
            rolls=RollRepository(session),
            workbooks=buildWorkbookMaker(),
            batchRows=settings.exportBatchRows,
            zone=ZoneInfo(settings.timezone),
        )
    )


# Available rolls matching the stock filters (the Inventory filters that
# apply to available rolls), leaving out rolls already on a truck. A search
# of only spaces is no search.
def getStockFilters(
    search: Annotated[str | None, Query(max_length=ROLL_SEARCH_MAX_LENGTH)] = None,
    film: ManyTexts = None,
    treatment: ManyTexts = None,
    micron: ManyNumbers = None,
    width: ManyNumbers = None,
    location: ManyTexts = None,
) -> RollFilters:
    return RollFilters(
        tab=RollTab.AVAILABLE,
        search=search.strip() or None if search else None,
        films=tuple(film or ()),
        treatments=tuple(treatment or ()),
        microns=tuple(micron or ()),
        widths=tuple(width or ()),
        locations=tuple(location or ()),
        offTrucks=True,
    )


StockFilterValues = Annotated[RollFilters, Depends(getStockFilters)]


def getCandidateQuery(
    customerId: Annotated[int, Query(gt=0)],
    filters: StockFilterValues,
    params: Annotated[PageParams, Depends(pageParams)],
) -> CandidateQuery:
    return CandidateQuery(customerId=customerId, filters=filters, params=params)


CandidateQueryValue = Annotated[CandidateQuery, Depends(getCandidateQuery)]


# The Offers list filters (issued dates in IST). A search of only spaces is no search.
def getOfferFilters(
    search: Annotated[str | None, Query(max_length=OFFER_SEARCH_MAX_LENGTH)] = None,
    status: Annotated[list[OfferStatus] | None, Query(max_length=ROLL_FILTER_MAX_VALUES)] = None,
    customerId: ManyIds = None,
    createdById: ManyIds = None,
    issuedFrom: date | None = None,
    issuedTo: date | None = None,
) -> OfferFilters:
    return OfferFilters(
        search=search.strip() or None if search else None,
        statuses=tuple(dict.fromkeys(status or ())),
        customerIds=tuple(customerId or ()),
        createdByIds=tuple(createdById or ()),
        issuedFrom=issuedFrom,
        issuedTo=issuedTo,
    )


OfferFilterValues = Annotated[OfferFilters, Depends(getOfferFilters)]
