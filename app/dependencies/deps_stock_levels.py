# Low-stock levels: the service behind /stock-levels.

from app.dependencies.deps_common import DbSession, getAuditService, getSettingsService
from app.repositories.repo_alerts import AlertRepository
from app.repositories.repo_masters import FilmRepository, TreatmentRepository
from app.repositories.repo_stock_levels import StockLevelRepository
from app.services.service_stock_levels import (
    StockLevelService,
    StockLevelServiceDependencies,
    StockLevelServiceInf,
)


def getStockLevelService(session: DbSession) -> StockLevelServiceInf:
    return StockLevelService(
        StockLevelServiceDependencies(
            session=session,
            levels=StockLevelRepository(session),
            films=FilmRepository(session),
            treatments=TreatmentRepository(session),
            alerts=AlertRepository(session),
            settings=getSettingsService(session),
            audit=getAuditService(session),
        )
    )
