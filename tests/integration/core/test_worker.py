# The worker schedules every job, and sends on exactly the live channels.

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.constants.const_notify import LIVE_CHANNELS
from app.core.config import Settings
from app.core.database import Database
from app.core.logs import getLogger
from app.dependencies.deps_notify import buildChannelRegistry, buildSendingKit
from app.worker import buildJobs


def testTheWorkerSchedulesEveryJob(settings: Settings) -> None:
    jobs = {job.name: job for job in buildJobs(settings)}
    assert set(jobs) == {
        "outboxDispatch",
        "cleanup",
        "staleDrafts",
        "holdExpiry",
        "holdWarnings",
        "offerExpiry",
        "loadAbandon",
        "stockAlerts",
        "digest",
        "stockSnapshot",
    }
    for name in ("cleanup", "stockSnapshot"):
        assert isinstance(jobs[name].trigger, CronTrigger)
    intervals = ("outboxDispatch", "staleDrafts", "holdExpiry", "holdWarnings", "offerExpiry")
    for name in (*intervals, "loadAbandon", "stockAlerts", "digest"):
        assert isinstance(jobs[name].trigger, IntervalTrigger)


async def testTheSendersMatchTheLiveChannels(settings: Settings, database: Database) -> None:
    kit = buildSendingKit(settings, getLogger("test.worker"))
    async with database.sessionFactory() as session:
        assert buildChannelRegistry(session, kit).channels() == LIVE_CHANNELS
