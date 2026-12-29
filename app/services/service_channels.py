# How a queued message leaves the building. Each channel (email now, WhatsApp
# later) is a ChannelSender strategy; the ChannelRegistry picks the one for an
# outbox row. A sender renders the row's template and hands the result to its
# provider adapter (pkg/mail's Mailer for email). Adding a channel = one new
# sender class registered in buildChannelRegistry, nothing else changes.

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from jinja2 import TemplateError

from app.constants.const_notify import CHANNEL_EMAIL
from app.constants.const_settings import SETTING_EMAIL_FROM
from app.pkg.files.file_store import FileNotStored, FileStore, FileStoreError
from app.pkg.mail.mailer import EmailAttachment, EmailMessage, MailDeliveryError, Mailer
from app.pkg.templates.renderer import TemplateRenderer
from app.services.service_settings import SettingsServiceInf

# The payload entry listing stored files to attach: [{key, fileName, mediaType}].
ATTACHMENTS_KEY = "attachments"
EMAIL_TEXT_TEMPLATE = "email/{template}.txt"
EMAIL_HTML_TEMPLATE = "email/{template}.html"


# One outbox row, as a sender needs it.
@dataclass(frozen=True)
class OutboundMessage:
    rowId: int
    channel: str
    template: str
    toAddress: str
    subject: str
    payload: Mapping[str, Any]
    attempts: int


# The provider accepted the message.
@dataclass(frozen=True)
class Delivery:
    providerMsgId: str | None


# The message didn't go. permanent = retrying won't help.
class ChannelSendError(Exception):
    def __init__(self, reason: str, permanent: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.permanent = permanent


class ChannelSenderInf(ABC):
    channel: str

    # Read what this run needs from the database. Called once per run, inside
    # the transaction that claims the rows, so no transaction stays open while
    # messages are sent.
    @abstractmethod
    async def prepare(self) -> None: ...

    # Render and send one message. Raises ChannelSendError.
    @abstractmethod
    async def send(self, message: OutboundMessage) -> Delivery: ...


@dataclass(frozen=True)
class EmailSenderDependencies:
    mailer: Mailer
    renderer: TemplateRenderer
    # where attached files are read from
    files: FileStore
    settings: SettingsServiceInf
    appUrl: str


class EmailSender(ChannelSenderInf):
    channel = CHANNEL_EMAIL

    def __init__(self, deps: EmailSenderDependencies) -> None:
        self.mailer = deps.mailer
        self.renderer = deps.renderer
        self.files = deps.files
        self.settings = deps.settings
        self.appUrl = deps.appUrl
        self.fromAddress: str | None = None

    # The sender address is a setting an admin can change (email_from).
    async def prepare(self) -> None:
        self.fromAddress = await self.settings.getText(SETTING_EMAIL_FROM)

    async def send(self, message: OutboundMessage) -> Delivery:
        if self.fromAddress is None:
            raise ChannelSendError("The email sender was not prepared", permanent=False)
        email = self.render(message, self.fromAddress)
        attachments = await self.attachmentsOf(message)
        if attachments:
            email = replace(email, attachments=attachments)
        try:
            receipt = await self.mailer.send(email)
        except MailDeliveryError as err:
            raise ChannelSendError(err.reason, permanent=err.permanent) from err
        return Delivery(providerMsgId=receipt.providerMessageId)

    # A broken or missing template is permanent: retrying renders it the same way.
    def render(self, message: OutboundMessage, sender: str) -> EmailMessage:
        context = {**message.payload, "subject": message.subject, "appUrl": self.appUrl}
        try:
            text = self.renderer.render(
                EMAIL_TEXT_TEMPLATE.format(template=message.template), context
            )
            html = self.renderer.render(
                EMAIL_HTML_TEMPLATE.format(template=message.template), context
            )
        except TemplateError as err:
            raise ChannelSendError(f"Template {message.template}: {err}", permanent=True) from err
        return EmailMessage(
            sender=sender, to=message.toAddress, subject=message.subject, text=text, html=html
        )

    # The stored files the payload lists. A file gone from storage is
    # permanent; storage failing may work later.
    async def attachmentsOf(self, message: OutboundMessage) -> tuple[EmailAttachment, ...]:
        attachments = []
        for listed in message.payload.get(ATTACHMENTS_KEY, ()):
            try:
                stored = await self.files.open(listed["key"])
                content = b"".join([chunk async for chunk in stored.chunks()])
            except FileNotStored as err:
                raise ChannelSendError(
                    f"Attachment {listed['key']} is gone", permanent=True
                ) from err
            except FileStoreError as err:
                raise ChannelSendError(f"Attachment unreadable: {err}", permanent=False) from err
            attachments.append(
                EmailAttachment(
                    fileName=listed["fileName"], mediaType=listed["mediaType"], content=content
                )
            )
        return tuple(attachments)


# The senders of one dispatch run, by channel.
class ChannelRegistry:
    def __init__(self, senders: Iterable[ChannelSenderInf]) -> None:
        self.senders = {sender.channel: sender for sender in senders}

    def channels(self) -> frozenset[str]:
        return frozenset(self.senders)

    # The sender for the channel, or None when this deployment has none.
    def senderFor(self, channel: str) -> ChannelSenderInf | None:
        return self.senders.get(channel)

    async def prepare(self) -> None:
        for sender in self.senders.values():
            await sender.prepare()
