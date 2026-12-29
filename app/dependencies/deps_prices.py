# Builders for the price list, and its filters read from the query string.

from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query

from app.constants.const_prices import PRICE_SEARCH_MAX_LENGTH, PriceKind
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService
from app.dependencies.deps_rolls import ManyIds, ManyTexts
from app.repositories.repo_masters import CustomerRepository, FilmRepository, TreatmentRepository
from app.repositories.repo_prices import PriceRepository
from app.schemas.schema_prices import PriceFilters
from app.services.service_prices import PriceService, PriceServiceDependencies, PriceServiceInf


def getPriceService(session: DbSession, settings: AppSettings) -> PriceServiceInf:
    return PriceService(
        PriceServiceDependencies(
            session=session,
            prices=PriceRepository(session),
            customers=CustomerRepository(session),
            films=FilmRepository(session),
            treatments=TreatmentRepository(session),
            audit=getAuditService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


# The price list filters. A search of only spaces is no search.
def getPriceFilters(
    kind: PriceKind = PriceKind.ALL,
    search: Annotated[str | None, Query(max_length=PRICE_SEARCH_MAX_LENGTH)] = None,
    film: ManyTexts = None,
    customerId: ManyIds = None,
    showPast: bool = False,
) -> PriceFilters:
    return PriceFilters(
        kind=kind,
        search=search.strip() or None if search else None,
        films=tuple(film or ()),
        customerIds=tuple(customerId or ()),
        showPast=showPast,
    )


PriceFilterValues = Annotated[PriceFilters, Depends(getPriceFilters)]
