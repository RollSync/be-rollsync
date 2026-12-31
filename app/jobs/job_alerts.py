# stockAlerts runs the hourly checks (low stock, then the integrity check);
# digest queues the daily summary soon after digest_time; stockSnapshot
# writes last month's closing stock once the month has ended.

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_digest import DIGEST_INTERVAL_MINUTES
from app.constants.const_jobs import (
    JOB_DIGEST,
    JOB_STOCK_ALERTS,
    JOB_STOCK_SNAPSHOT,
    STOCK_ALERTS_INTERVAL_MINUTES,
    STOCK_SNAPSHOT_HOUR,
    STOCK_SNAPSHOT_MINUTE,
)
from app.core.config import Settings
from app.core.logs import AppLogger
from app.dependencies.deps_alerts import (
    buildDigestService,
    buildStockAlertService,
    buildStockSnapshotService,
)
from app.jobs.base_job import ScheduledJob


def stockAlertsJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        service = buildStockAlertService(session, settings)
        low = await service.checkLowStock()
        if low.opened or low.closed:
            logger.info("low stock alerts", opened=low.opened, closed=low.closed)
        rolls = await service.checkIntegrity()
        if rolls:
            logger.warning("integrity check found rolls", rolls=rolls)

    return ScheduledJob(
        name=JOB_STOCK_ALERTS,
        trigger=IntervalTrigger(minutes=STOCK_ALERTS_INTERVAL_MINUTES),
        run=run,
    )


def digestJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        queued = await buildDigestService(session, settings).sendDue()
        if queued:
            logger.info("daily digest queued", messages=queued)

    return ScheduledJob(
        name=JOB_DIGEST, trigger=IntervalTrigger(minutes=DIGEST_INTERVAL_MINUTES), run=run
    )


def stockSnapshotJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        written = await buildStockSnapshotService(session, settings).snapshotDue()
        if written:
            logger.info("month-end stock snapshot written", rows=written)

    return ScheduledJob(
        name=JOB_STOCK_SNAPSHOT,
        trigger=CronTrigger(
            hour=STOCK_SNAPSHOT_HOUR, minute=STOCK_SNAPSHOT_MINUTE, timezone=settings.timezone
        ),
        run=run,
    )
