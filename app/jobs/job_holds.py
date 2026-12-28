# holdExpiry ends holds past their expiry every minute (their rolls go back to
# stock); holdWarnings tells people about holds ending soon every five minutes.

from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import (
    HOLD_EXPIRY_INTERVAL_MINUTES,
    HOLD_WARNINGS_INTERVAL_MINUTES,
    JOB_HOLD_EXPIRY,
    JOB_HOLD_WARNINGS,
)
from app.core.config import Settings
from app.core.logs import AppLogger
from app.dependencies.deps_holds import buildHoldExpiryService
from app.jobs.base_job import ScheduledJob


def holdExpiryJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        ended = await buildHoldExpiryService(session, settings).expireDue()
        if ended:
            logger.info("holds expired", holds=ended)

    return ScheduledJob(
        name=JOB_HOLD_EXPIRY,
        trigger=IntervalTrigger(minutes=HOLD_EXPIRY_INTERVAL_MINUTES),
        run=run,
    )


def holdWarningsJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        warned = await buildHoldExpiryService(session, settings).warnEndingSoon()
        if warned:
            logger.info("hold warnings sent", holds=warned)

    return ScheduledJob(
        name=JOB_HOLD_WARNINGS,
        trigger=IntervalTrigger(minutes=HOLD_WARNINGS_INTERVAL_MINUTES),
        run=run,
    )
