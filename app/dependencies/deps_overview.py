# The Overview and its "needs attention" list.

from zoneinfo import ZoneInfo

from app.dependencies.deps_common import AppSettings, DbSession
from app.dependencies.deps_reports import buildWorkbookMaker
from app.repositories.repo_attention import AttentionRepository
from app.repositories.repo_overview import OverviewRepository
from app.repositories.repo_stock_levels import StockLevelRepository
from app.services.service_attention import (
    AttentionService,
    AttentionServiceDependencies,
    AttentionServiceInf,
)
from app.services.service_overview import (
    OverviewService,
    OverviewServiceDependencies,
    OverviewServiceInf,
)


def getOverviewService(session: DbSession, settings: AppSettings) -> OverviewServiceInf:
    return OverviewService(
        OverviewServiceDependencies(
            figures=OverviewRepository(session),
            workbooks=buildWorkbookMaker(),
            zone=ZoneInfo(settings.timezone),
        )
    )


def getAttentionService(session: DbSession, settings: AppSettings) -> AttentionServiceInf:
    return AttentionService(
        AttentionServiceDependencies(
            waiting=AttentionRepository(session),
            levels=StockLevelRepository(session),
            zone=ZoneInfo(settings.timezone),
        )
    )
