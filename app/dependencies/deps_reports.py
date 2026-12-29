# Builders for Excel downloads.

from zoneinfo import ZoneInfo

from app.dependencies.deps_common import AppSettings, DbSession
from app.dependencies.deps_rolls import buildRollService
from app.services.service_reports import (
    ReportService,
    ReportServiceDependencies,
    ReportServiceInf,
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
