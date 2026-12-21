# Sends due outbox rows (the outboxDispatch job, every 30 seconds). Claiming,
# sending and recording each happen separately, so no transaction stays open
# while a provider is called: claim (one short transaction) -> send each row
# -> record each result (one short transaction per row). A crash mid-send
# leaves the row leased; it is retried when the lease runs out.

from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_notify import (
    OUTBOX_BATCH_SIZE,
    OUTBOX_DEAD,
    OUTBOX_ERROR_MAX_LENGTH,
    OUTBOX_LEASE_SECONDS,
    OUTBOX_MAX_ATTEMPTS,
    OUTBOX_PENDING,
    OUTBOX_RETRY_BASE_MINUTES,
    OUTBOX_SENT,
)
from app.core.database import transaction
from app.core.logs import AppLogger
from app.models.model_notify import NotificationOutbox
from app.pkg.utils.time import nowUtc
from app.repositories.repo_outbox import OutboxClaim, OutboxRepositoryInf, OutboxResult
from app.services.service_channels import ChannelRegistry, ChannelSendError, OutboundMessage

GAVE_UP_REASON = "Gave up: the worker stopped during every try"
NO_SENDER_REASON = "No sender for channel {channel}"


# What one run did.
@dataclass(frozen=True)
class DispatchReport:
    expired: int
    sent: int
    retrying: int
    dead: int


@dataclass(frozen=True)
class OutboxServiceDependencies:
    session: AsyncSession
    outbox: OutboxRepositoryInf
    channels: ChannelRegistry
    logger: AppLogger


class OutboxServiceInf(ABC):
    @abstractmethod
    async def dispatchDue(self) -> DispatchReport: ...


class OutboxService(OutboxServiceInf):
    def __init__(self, deps: OutboxServiceDependencies) -> None:
        self.session = deps.session
        self.outbox = deps.outbox
        self.channels = deps.channels
        self.logger = deps.logger

    async def dispatchDue(self) -> DispatchReport:
        now = nowUtc()
        async with transaction(self.session):
            expired = await self.outbox.expireDue(now)
            rows = await self.outbox.claimDue(
                OutboxClaim(
                    now=now,
                    limit=OUTBOX_BATCH_SIZE,
                    leaseUntil=now + timedelta(seconds=OUTBOX_LEASE_SECONDS),
                )
            )
            messages = [messageOf(row) for row in rows]
            if messages:
                await self.channels.prepare()
        tally: Counter[str] = Counter()
        for message in messages:
            result = await self.deliver(message)
            async with transaction(self.session):
                recorded = await self.outbox.record(result)
            tally[result.status] += 1
            if recorded:
                self.logResult(message, result)
            else:
                self.logger.warning(
                    "outbox result not recorded, the row was taken over", outboxId=message.rowId
                )
        return DispatchReport(
            expired=expired,
            sent=tally[OUTBOX_SENT],
            retrying=tally[OUTBOX_PENDING],
            dead=tally[OUTBOX_DEAD],
        )

    # Send one message and decide what becomes of it.
    async def deliver(self, message: OutboundMessage) -> OutboxResult:
        if message.attempts > OUTBOX_MAX_ATTEMPTS:
            return failed(message, ChannelSendError(GAVE_UP_REASON, permanent=True))
        sender = self.channels.senderFor(message.channel)
        if sender is None:
            reason = NO_SENDER_REASON.format(channel=message.channel)
            return failed(message, ChannelSendError(reason, permanent=True))
        try:
            delivery = await sender.send(message)
        except ChannelSendError as err:
            return failed(message, err)
        return OutboxResult(
            rowId=message.rowId,
            status=OUTBOX_SENT,
            at=nowUtc(),
            providerMsgId=delivery.providerMsgId,
        )

    def logResult(self, message: OutboundMessage, result: OutboxResult) -> None:
        fields = {
            "outboxId": message.rowId,
            "channel": message.channel,
            "template": message.template,
            "attempt": message.attempts,
            "status": result.status,
        }
        if result.status == OUTBOX_DEAD:
            self.logger.error("outbox message dead", error=result.error, **fields)
        elif result.status == OUTBOX_PENDING:
            self.logger.warning("outbox message will be retried", error=result.error, **fields)
        else:
            self.logger.info("outbox message sent", **fields)


def messageOf(row: NotificationOutbox) -> OutboundMessage:
    return OutboundMessage(
        rowId=row.id,
        channel=row.channel,
        template=row.template,
        toAddress=row.toAddress,
        subject=row.subject,
        payload=dict(row.payload),
        attempts=row.attempts,
    )


# A failed send: dead when permanent or out of tries, otherwise retried after
# 1, 2, 4 … minutes.
def failed(message: OutboundMessage, err: ChannelSendError) -> OutboxResult:
    error = err.reason[:OUTBOX_ERROR_MAX_LENGTH]
    if err.permanent or message.attempts >= OUTBOX_MAX_ATTEMPTS:
        return OutboxResult(rowId=message.rowId, status=OUTBOX_DEAD, at=nowUtc(), error=error)
    return OutboxResult(
        rowId=message.rowId,
        status=OUTBOX_PENDING,
        at=nextTry(nowUtc(), message.attempts),
        error=error,
    )


def nextTry(now: datetime, attempts: int) -> datetime:
    return now + timedelta(minutes=OUTBOX_RETRY_BASE_MINUTES * 2 ** (attempts - 1))
