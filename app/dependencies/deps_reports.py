# Builders for reports and Excel downloads, and the query of each report tab.

from datetime import date
from zoneinfo import ZoneInfo

from app.constants.const_reports import ClosingGroup, PeriodGroup
from app.dependencies.deps_common import AppSettings, DbSession
from app.dependencies.deps_rolls import ManyIds, ManyTexts, buildRollService
from app.repositories.repo_stock_reports import StockReportRepository
from app.schemas.schema_reports import ClosingStockQuery, PeriodQuery
from app.services.service_reports import (
    ReportService,
    ReportServiceDependencies,
    ReportServiceInf,
)
from app.services.service_stock_reports import (
    StockReportService,
    StockReportServiceDependencies,
    StockReportServiceInf,
)
from app.services.service_workbooks import WorkbookMaker


def buildWorkbookMaker() -> WorkbookMaker:
    return WorkbookMaker()


def getReportService(session: DbSession, settings: AppSettings) -> ReportServiceInf:
    return ReportService(
        ReportServiceDependencies(
            rolls=buildRollService(session),
            workbooks=buildWorkbookMaker(),
            batchRows=settings.exportBatchRows,
            zone=ZoneInfo(settings.timezone),
        )
    )


def getStockReportService(session: DbSession, settings: AppSettings) -> StockReportServiceInf:
    return StockReportService(
        StockReportServiceDependencies(
            reports=StockReportRepository(session),
            workbooks=buildWorkbookMaker(),
            zone=ZoneInfo(settings.timezone),
        )
    )


def closingQuery(
    asOn: date,
    groupBy: ClosingGroup = ClosingGroup.SPEC,
    film: ManyTexts = None,
    supplierId: ManyIds = None,
) -> ClosingStockQuery:
    return ClosingStockQuery(
        asOn=asOn, groupBy=groupBy, films=tuple(film or ()), supplierIds=tuple(supplierId or ())
    )


def periodQuery(
    dateFrom: date,
    dateTo: date,
    groupBy: PeriodGroup = PeriodGroup.PARTY,
    film: ManyTexts = None,
) -> PeriodQuery:
    return PeriodQuery(dateFrom=dateFrom, dateTo=dateTo, groupBy=groupBy, films=tuple(film or ()))
