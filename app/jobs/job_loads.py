# loadAbandon abandons open loading lists nobody scanned on or changed for
# load_abandon_hours, every 15 minutes. Their rolls stay as they are.

from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import JOB_LOAD_ABANDON, LOAD_ABANDON_INTERVAL_MINUTES
from app.core.config import Settings
from app.core.logs import AppLogger
from app.dependencies.deps_loads import buildLoadChangeService
from app.jobs.base_job import ScheduledJob
from app.pkg.utils.time import nowUtc


def loadAbandonJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        abandoned = await buildLoadChangeService(session, settings).abandonIdle(nowUtc())
        if abandoned:
            logger.info("idle loading lists abandoned", loads=abandoned)

    return ScheduledJob(
        name=JOB_LOAD_ABANDON,
        trigger=IntervalTrigger(minutes=LOAD_ABANDON_INTERVAL_MINUTES),
        run=run,
    )
