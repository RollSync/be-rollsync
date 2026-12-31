# Builders for the scheduled checks: low stock and integrity alerts, the
# daily summary email and the month-end stock snapshot.

from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.dependencies.deps_common import getNotifyService, getSettingsService
from app.repositories.repo_alerts import AlertRepository
from app.repositories.repo_digest import DigestRepository
from app.repositories.repo_integrity import IntegrityRepository
from app.repositories.repo_outbox import OutboxRepository
from app.repositories.repo_overview import OverviewRepository
from app.repositories.repo_stock_levels import StockLevelRepository
from app.repositories.repo_stock_reports import StockReportRepository
from app.repositories.repo_users import UserRepository
from app.services.service_digest import (
    DigestService,
    DigestServiceDependencies,
    DigestServiceInf,
)
from app.services.service_stock_alerts import (
    StockAlertService,
    StockAlertServiceDependencies,
    StockAlertServiceInf,
)
from app.services.service_stock_snapshots import (
    StockSnapshotService,
    StockSnapshotServiceDependencies,
    StockSnapshotServiceInf,
)


def buildStockAlertService(session: AsyncSession, settings: Settings) -> StockAlertServiceInf:
    return StockAlertService(
        StockAlertServiceDependencies(
            session=session,
            levels=StockLevelRepository(session),
            alerts=AlertRepository(session),
            integrity=IntegrityRepository(session),
            users=UserRepository(session),
            notify=getNotifyService(session, settings),
            settings=getSettingsService(session),
        )
    )


def buildDigestService(session: AsyncSession, settings: Settings) -> DigestServiceInf:
    return DigestService(
        DigestServiceDependencies(
            session=session,
            figures=OverviewRepository(session),
            digest=DigestRepository(session),
            levels=StockLevelRepository(session),
            users=UserRepository(session),
            outbox=OutboxRepository(session),
            notify=getNotifyService(session, settings),
            settings=getSettingsService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


def buildStockSnapshotService(session: AsyncSession, settings: Settings) -> StockSnapshotServiceInf:
    return StockSnapshotService(
        StockSnapshotServiceDependencies(
            session=session,
            reports=StockReportRepository(session),
            zone=ZoneInfo(settings.timezone),
        )
    )
