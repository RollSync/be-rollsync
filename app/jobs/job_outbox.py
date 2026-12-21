# outboxDispatch: sends waiting messages every 30 seconds (system design §12.4).

from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_jobs import JOB_OUTBOX_DISPATCH
from app.constants.const_notify import OUTBOX_POLL_SECONDS
from app.dependencies.deps_notify import SendingKit, buildOutboxService
from app.jobs.base_job import ScheduledJob


def outboxDispatchJob(kit: SendingKit) -> ScheduledJob:
    async def run(session: AsyncSession) -> None:
        report = await buildOutboxService(session, kit).dispatchDue()
        if report.sent or report.retrying or report.dead or report.expired:
            kit.logger.info(
                "outbox dispatched",
                sent=report.sent,
                retrying=report.retrying,
                dead=report.dead,
                expired=report.expired,
            )

    return ScheduledJob(
        name=JOB_OUTBOX_DISPATCH,
        trigger=IntervalTrigger(seconds=OUTBOX_POLL_SECONDS),
        run=run,
    )
