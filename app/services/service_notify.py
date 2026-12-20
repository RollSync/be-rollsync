# Queues emails in the outbox, inside the caller's transaction; the
# outboxDispatch job sends them.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from app.constants.const_notify import KIND_SECURITY, SECURITY_DEDUPE_KEY_FORMAT
from app.repositories.repo_outbox import OutboxRepositoryInf


@dataclass(frozen=True)
class Recipient:
    userId: int
    email: str


# An urgent security email about one audited event.
@dataclass(frozen=True)
class SecurityAlert:
    subject: str
    auditId: int
    details: dict[str, Any]


class NotifyServiceInf(ABC):
    @abstractmethod
    async def queueSecurityAlert(self, recipient: Recipient, alert: SecurityAlert) -> None: ...


class NotifyService(NotifyServiceInf):
    def __init__(self, outbox: OutboxRepositoryInf) -> None:
        self.outbox = outbox

    async def queueSecurityAlert(self, recipient: Recipient, alert: SecurityAlert) -> None:
        dedupeKey = SECURITY_DEDUPE_KEY_FORMAT.format(
            auditId=alert.auditId, userId=recipient.userId
        )
        await self.outbox.queue(
            {
                "kind": KIND_SECURITY,
                "to_user_id": recipient.userId,
                "to_email": recipient.email,
                "subject": alert.subject,
                "payload": alert.details,
                "dedupe_key": dedupeKey,
            }
        )
