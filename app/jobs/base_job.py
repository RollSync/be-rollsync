# Runs scheduled jobs under a Postgres advisory lock, so a job never runs twice
# at once, even if two workers are started by mistake. A job only calls a
# service: it gets a fresh session and the service owns the transaction.

import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from apscheduler.triggers.base import BaseTrigger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.constants.const_jobs import JOB_LOCK_PREFIX
from app.core.database import Database
from app.core.logs import AppLogger


# A job the worker schedules: its name (also its lock), when it runs, and what it does.
@dataclass(frozen=True)
class ScheduledJob:
    name: str
    trigger: BaseTrigger
    run: Callable[[AsyncSession], Awaitable[None]]


class JobRunner:
    def __init__(self, database: Database, logger: AppLogger) -> None:
        self.database = database
        self.logger = logger

    # Run the job when its lock is free; skip it when another run holds it. A
    # failure is logged and never stops the worker.
    async def runLocked(self, job: ScheduledJob) -> None:
        key = self.lockKey(job.name)
        async with self.database.engine.connect() as lockConnection:
            if not await self.tryLock(lockConnection, key):
                self.logger.info("job skipped, already running", job=job.name)
                return
            try:
                await self.runJob(job)
            finally:
                await self.unlock(lockConnection, key)

    async def runJob(self, job: ScheduledJob) -> None:
        started = time.perf_counter()
        try:
            async with self.database.sessionFactory() as session:
                await job.run(session)
        except Exception:
            self.logger.exception("job failed", job=job.name, durationMs=self.msSince(started))
            return
        self.logger.info("job finished", job=job.name, durationMs=self.msSince(started))

    # The lock is session-level, so the transaction is committed straight away
    # instead of sitting idle while the job runs.
    async def tryLock(self, connection: AsyncConnection, key: int) -> bool:
        acquired = (
            await connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
        ).scalar_one()
        await connection.commit()
        return bool(acquired)

    async def unlock(self, connection: AsyncConnection, key: int) -> None:
        await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
        await connection.commit()

    # A stable signed 64-bit key per job name (Python's hash() changes between runs).
    def lockKey(self, name: str) -> int:
        digest = hashlib.sha256(f"{JOB_LOCK_PREFIX}{name}".encode()).digest()
        return int.from_bytes(digest[:8], "big", signed=True)

    def msSince(self, started: float) -> float:
        return round((time.perf_counter() - started) * 1000, 1)
