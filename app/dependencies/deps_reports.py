# Builders for Excel downloads.

from zoneinfo import ZoneInfo

from app.dependencies.deps_common import AppSettings, DbSession
from app.dependencies.deps_rolls import buildRollService
from app.services.service_reports import (
    ReportService,
    ReportServiceDependencies,
    ReportServiceInf,
)


def getReportService(session: DbSession, settings: AppSettings) -> ReportServiceInf:
    return ReportService(
        ReportServiceDependencies(
            rolls=buildRollService(session),
            batchRows=settings.exportBatchRows,
            zone=ZoneInfo(settings.timezone),
        )
    )
