# The Mailer interface every email provider implements.

from abc import ABC, abstractmethod
from dataclasses import dataclass


# A file sent with a message (an offer's PDF).
@dataclass(frozen=True)
class EmailAttachment:
    fileName: str
    mediaType: str
    content: bytes


@dataclass(frozen=True)
class EmailMessage:
    sender: str
    to: str
    subject: str
    text: str
    html: str
    attachments: tuple[EmailAttachment, ...] = ()


# The provider's id for an accepted message (None when it gives none).
@dataclass(frozen=True)
class MailReceipt:
    providerMessageId: str | None


# A message the provider didn't accept. permanent = retrying won't help (a bad
# address, a rejected sender); otherwise it may work later (outage, throttling).
class MailDeliveryError(Exception):
    def __init__(self, reason: str, permanent: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.permanent = permanent


class Mailer(ABC):
    # Hand one message to the provider. Raises MailDeliveryError.
    @abstractmethod
    async def send(self, message: EmailMessage) -> MailReceipt: ...
