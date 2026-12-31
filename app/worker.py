# Starts APScheduler and runs the jobs in app/jobs until SIGTERM.
# Run with: python -m app.worker

import asyncio
import signal

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.constants.const_jobs import JOB_MISFIRE_GRACE_SECONDS
from app.core.config import Settings, getSettings
from app.core.database import Database
from app.core.logs import LogOptions, getLogger, initLogger
from app.dependencies.deps_files import FileKit, buildFileStore
from app.dependencies.deps_notify import buildSendingKit
from app.jobs.base_job import JobRunner, ScheduledJob
from app.jobs.job_alerts import digestJob, stockAlertsJob, stockSnapshotJob
from app.jobs.job_cleanup import cleanupJob
from app.jobs.job_holds import holdExpiryJob, holdWarningsJob
from app.jobs.job_inward_drafts import staleDraftsJob
from app.jobs.job_loads import loadAbandonJob
from app.jobs.job_offers import offerExpiryJob
from app.jobs.job_outbox import outboxDispatchJob


# Each jobs/job_<area>.py exposes its ScheduledJob(s); list them here (system design §12.4).
def buildJobs(settings: Settings) -> tuple[ScheduledJob, ...]:
    kit = buildSendingKit(settings, getLogger("app.jobs.outbox"))
    receiving = FileKit(settings=settings, fileStore=buildFileStore(settings))
    return (
        outboxDispatchJob(kit),
        cleanupJob(settings.timezone, getLogger("app.jobs.cleanup")),
        staleDraftsJob(receiving, getLogger("app.jobs.staleDrafts")),
        holdExpiryJob(settings, getLogger("app.jobs.holdExpiry")),
        holdWarningsJob(settings, getLogger("app.jobs.holdWarnings")),
        offerExpiryJob(settings, getLogger("app.jobs.offerExpiry")),
        loadAbandonJob(settings, getLogger("app.jobs.loadAbandon")),
        stockAlertsJob(settings, getLogger("app.jobs.stockAlerts")),
        digestJob(settings, getLogger("app.jobs.digest")),
        stockSnapshotJob(settings, getLogger("app.jobs.stockSnapshot")),
    )


async def main() -> None:
    settings = getSettings()
    initLogger(LogOptions.fromSettings(settings))
    logger = getLogger("app.worker")
    database = Database(settings, getLogger("app.database"))
    await database.connectWithRetry()
    jobs = buildJobs(settings)
    runner = JobRunner(database, getLogger("app.jobs"))
    scheduler = buildScheduler(settings.timezone, runner, jobs)
    stop = waitForStopSignal()
    scheduler.start()
    logger.info("worker started", jobs=[job.name for job in jobs], mailer=settings.mailer)
    await stop.wait()
    scheduler.shutdown(wait=False)
    await database.dispose()
    logger.info("worker stopped")


# A scheduler with every job registered. A late job is run once, not several times.
def buildScheduler(
    timezone: str, runner: JobRunner, jobs: tuple[ScheduledJob, ...]
) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(
        timezone=timezone,
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": JOB_MISFIRE_GRACE_SECONDS,
        },
    )
    for job in jobs:
        scheduler.add_job(runner.runLocked, job.trigger, args=(job,), id=job.name, name=job.name)
    return scheduler


# An event set when the process is asked to stop.
def waitForStopSignal() -> asyncio.Event:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for stopSignal in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(stopSignal, stop.set)
    return stop


if __name__ == "__main__":
    asyncio.run(main())
