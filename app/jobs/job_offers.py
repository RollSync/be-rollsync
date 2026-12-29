# offerExpiry ends live offers past their last valid day, every hour.

from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import JOB_OFFER_EXPIRY, OFFER_EXPIRY_INTERVAL_MINUTES
from app.core.config import Settings
from app.core.logs import AppLogger
from app.dependencies.deps_offers import buildOfferExpiryService
from app.jobs.base_job import ScheduledJob


def offerExpiryJob(settings: Settings, logger: AppLogger) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        expired = await buildOfferExpiryService(session, settings).expireDue()
        if expired:
            logger.info("offers expired", offers=expired)

    return ScheduledJob(
        name=JOB_OFFER_EXPIRY,
        trigger=IntervalTrigger(minutes=OFFER_EXPIRY_INTERVAL_MINUTES),
        run=run,
    )
