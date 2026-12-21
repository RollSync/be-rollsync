# cleanup: deletes old sessions, failed-login rows and finished messages every
# night at 02:00 (system design §12.4).

from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import CLEANUP_HOUR, CLEANUP_MINUTE, JOB_CLEANUP
from app.core.logs import AppLogger
from app.dependencies.deps_notify import buildCleanupService
from app.jobs.base_job import ScheduledJob


def cleanupJob(timezone: str, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        report = await buildCleanupService(session).run()
        logger.info(
            "cleanup done",
            sessions=report.sessions,
            loginFailures=report.loginFailures,
            outbox=report.outbox,
        )

    return ScheduledJob(
        name=JOB_CLEANUP,
        trigger=CronTrigger(hour=CLEANUP_HOUR, minute=CLEANUP_MINUTE, timezone=timezone),
        run=run,
    )
