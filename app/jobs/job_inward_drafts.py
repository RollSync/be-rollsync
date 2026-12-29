# staleDrafts: removes drafts of inwards left behind every 15 minutes: uploads
# cut off while reading (the server stopped) and drafts unconfirmed past
# IMPORT_DRAFT_RETENTION_HOURS, with their stored files.

from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import JOB_STALE_DRAFTS, STALE_DRAFTS_INTERVAL_MINUTES
from app.core.logs import AppLogger
from app.dependencies.deps_files import FileKit
from app.dependencies.deps_inwards import buildInwardDraftService
from app.jobs.base_job import ScheduledJob


def staleDraftsJob(kit: FileKit, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        removed = await buildInwardDraftService(session, kit).removeStaleDrafts()
        if removed:
            logger.info("stale drafts removed", drafts=removed)

    return ScheduledJob(
        name=JOB_STALE_DRAFTS,
        trigger=IntervalTrigger(minutes=STALE_DRAFTS_INTERVAL_MINUTES),
        run=run,
    )
