# The notification outbox (notification_outbox): queueing, claiming due rows
# for the worker, recording what happened, and the nightly clean-up.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, delete, select, update
from sqlalchemy.dialects.postgresql import insert

from app.constants.const_notify import (
    OUTBOX_EXPIRED,
    OUTBOX_PENDING,
    OUTBOX_SENDING,
    OUTBOX_SENT,
)
from app.models.model_notify import NotificationOutbox
from app.repositories.base_repository import BaseRepository, rowCount

DUE_STATUSES = (OUTBOX_PENDING, OUTBOX_SENDING)
FINISHED_STATUSES = (OUTBOX_SENT, OUTBOX_EXPIRED)


# Claim up to `limit` due rows at `now`; each is leased until `leaseUntil`.
@dataclass(frozen=True)
class OutboxClaim:
    now: datetime
    limit: int
    leaseUntil: datetime


# What became of one send.
@dataclass(frozen=True)
class OutboxResult:
    rowId: int
    status: str
    at: datetime
    providerMsgId: str | None = None
    error: str | None = None


class OutboxRepositoryInf(ABC):
    @abstractmethod
    async def queue(self, values: dict[str, Any]) -> bool: ...

    @abstractmethod
    async def expireDue(self, now: datetime) -> int: ...

    @abstractmethod
    async def claimDue(self, claim: OutboxClaim) -> Sequence[NotificationOutbox]: ...

    @abstractmethod
    async def record(self, result: OutboxResult) -> bool: ...

    @abstractmethod
    async def deleteFinished(self, createdBefore: datetime) -> int: ...

    @abstractmethod
    async def hasEvent(self, eventKey: str) -> bool: ...


class OutboxRepository(BaseRepository[NotificationOutbox], OutboxRepositoryInf):
    model = NotificationOutbox

    # Queue one message (column name -> value). False when its dedupe_key was
    # already queued, so the same message is never queued twice.
    async def queue(self, values: dict[str, Any]) -> bool:
        statement = insert(cast(Table, NotificationOutbox.__table__)).values(**values)
        result = await self.session.execute(
            statement.on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(
                NotificationOutbox.__table__.c.id
            )
        )
        return result.first() is not None

    # Give up on unsent rows whose expires_at has passed. Returns how many.
    async def expireDue(self, now: datetime) -> int:
        statement = (
            update(NotificationOutbox)
            .where(
                NotificationOutbox.status.in_(DUE_STATUSES),
                NotificationOutbox.nextAttemptAt <= now,
                NotificationOutbox.expiresAt <= now,
            )
            .values(status=OUTBOX_EXPIRED)
        )
        return rowCount(await self.session.execute(statement))

    # Mark up to claim.limit due rows as sending, oldest due first, skipping
    # rows another worker holds. Each claim counts as an attempt, so a message
    # that crashes the worker every time still ends up dead.
    async def claimDue(self, claim: OutboxClaim) -> Sequence[NotificationOutbox]:
        due = (
            select(NotificationOutbox.id)
            .where(
                NotificationOutbox.status.in_(DUE_STATUSES),
                NotificationOutbox.nextAttemptAt <= claim.now,
            )
            .order_by(NotificationOutbox.nextAttemptAt, NotificationOutbox.id)
            .limit(claim.limit)
            .with_for_update(skip_locked=True)
        )
        statement = (
            update(NotificationOutbox)
            .where(NotificationOutbox.id.in_(due.scalar_subquery()))
            .values(
                status=OUTBOX_SENDING,
                attempts=NotificationOutbox.attempts + 1,
                nextAttemptAt=claim.leaseUntil,
            )
            .returning(NotificationOutbox)
            .execution_options(synchronize_session=False)
        )
        rows = (await self.session.scalars(statement)).all()
        return sorted(rows, key=lambda row: (row.nextAttemptAt, row.id))

    # Store the outcome of a claimed row: sent, pending again (with
    # nextAttemptAt in result.at) or dead. False when the row was no longer
    # being sent (its lease ran out and another run took it).
    async def record(self, result: OutboxResult) -> bool:
        values: dict[str, Any] = {"status": result.status, "lastError": result.error}
        if result.status == OUTBOX_SENT:
            values |= {"sentAt": result.at, "providerMsgId": result.providerMsgId}
        elif result.status == OUTBOX_PENDING:
            values |= {"nextAttemptAt": result.at}
        statement = (
            update(NotificationOutbox)
            .where(
                NotificationOutbox.id == result.rowId,
                NotificationOutbox.status == OUTBOX_SENDING,
            )
            .values(**values)
        )
        return rowCount(await self.session.execute(statement)) == 1

    # Whether a message for this event was queued for anyone (dedupe keys
    # start with the event key).
    async def hasEvent(self, eventKey: str) -> bool:
        prefix = eventKey.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = select(NotificationOutbox.id).where(
            NotificationOutbox.dedupeKey.like(prefix + ":%", escape="\\")
        )
        return await self.session.scalar(statement.limit(1)) is not None

    # Delete sent and expired rows created before the cut-off (dead rows stay
    # for an admin to look at). Returns how many.
    async def deleteFinished(self, createdBefore: datetime) -> int:
        statement = delete(NotificationOutbox).where(
            NotificationOutbox.status.in_(FINISHED_STATUSES),
            NotificationOutbox.createdAt < createdBefore,
        )
        return rowCount(await self.session.execute(statement))
