# Queues messages in the outbox, inside the caller's transaction; the
# outboxDispatch job sends them. One notice becomes one row per channel the
# recipient gets it on (email, and WhatsApp once that channel is live).
# Non-urgent notices wait until quiet hours end, unless they would be useless
# by then (their expiresAt comes first).

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.constants.const_notify import (
    ADMIN_DEFAULT_KINDS,
    CHANNEL_DEFAULTS,
    CHANNEL_EMAIL,
    CHANNEL_WHATSAPP,
    KIND_SECURITY,
    OUTBOX_DEDUPE_KEY_FORMAT,
    SECURITY_EVENT_KEY_FORMAT,
)
from app.constants.const_settings import SETTING_QUIET_HOURS
from app.core.permissions import Role
from app.models.model_users import User
from app.pkg.utils.time import nowUtc
from app.repositories.repo_notify_prefs import NotifyPrefRepositoryInf
from app.repositories.repo_outbox import OutboxRepositoryInf
from app.services.service_settings import SettingsServiceInf

TIME_WINDOW_SEPARATOR = "-"


@dataclass(frozen=True)
class Recipient:
    userId: int
    email: str
    phone: str | None = None
    whatsappOptedIn: bool = False
    isAdmin: bool = False


# Something to tell a user. eventKey names the event once (e.g. "security:42");
# with the user and channel it makes each row's dedupe key. expiresAt is when
# the notice stops being useful: it is never held for quiet hours past it, and
# is given up on if still unsent then.
@dataclass(frozen=True)
class Notice:
    kind: str
    template: str
    subject: str
    eventKey: str
    payload: dict[str, Any]
    expiresAt: datetime | None = None


# An email to someone outside RollSync (a customer), sent at once: there are
# no preferences or quiet hours to follow. dedupeKey names this one message.
@dataclass(frozen=True)
class ExternalEmail:
    kind: str
    template: str
    subject: str
    toAddress: str
    dedupeKey: str
    payload: dict[str, Any]


# An urgent security message about one audited event.
@dataclass(frozen=True)
class SecurityAlert:
    template: str
    subject: str
    auditId: int
    details: dict[str, Any]


# How a kind reaches a user: whether it is urgent, the user's saved choices
# (channel -> on/off) and what an unsaved channel means for this user.
@dataclass(frozen=True)
class ChannelChoices:
    urgent: bool
    saved: Mapping[str, bool]
    defaults: Mapping[str, bool] = CHANNEL_DEFAULTS


# A row to write: the channel and the address on it.
@dataclass(frozen=True)
class Route:
    channel: str
    address: str


@dataclass(frozen=True)
class NotifyServiceDependencies:
    outbox: OutboxRepositoryInf
    prefs: NotifyPrefRepositoryInf
    settings: SettingsServiceInf
    liveChannels: frozenset[str]
    timezone: str


class NotifyServiceInf(ABC):
    @abstractmethod
    async def queue(self, recipient: Recipient, notice: Notice) -> int: ...

    @abstractmethod
    async def queueSecurityAlert(self, recipient: Recipient, alert: SecurityAlert) -> None: ...

    # False when the same message was already queued.
    @abstractmethod
    async def queueExternal(self, email: ExternalEmail) -> bool: ...


class NotifyService(NotifyServiceInf):
    def __init__(self, deps: NotifyServiceDependencies) -> None:
        self.outbox = deps.outbox
        self.prefs = deps.prefs
        self.settings = deps.settings
        self.liveChannels = deps.liveChannels
        self.zone = ZoneInfo(deps.timezone)

    # Queue the notice on each channel the recipient gets it on. Returns how
    # many rows were written (a notice already queued is not queued again).
    async def queue(self, recipient: Recipient, notice: Notice) -> int:
        choices = ChannelChoices(
            urgent=await self.prefs.isUrgent(notice.kind),
            saved=await self.prefs.choices(recipient.userId, notice.kind),
            defaults=channelDefaults(notice.kind, recipient.isAdmin),
        )
        sendAfter = None if choices.urgent else heldUntil(await self.quietHoursEnd(), notice)
        queued = 0
        for route in routesFor(recipient, choices):
            if route.channel not in self.liveChannels:
                continue
            values = rowOf(recipient, notice, route)
            if sendAfter is not None:
                values["next_attempt_at"] = sendAfter
            if await self.outbox.queue(values):
                queued += 1
        return queued

    async def queueSecurityAlert(self, recipient: Recipient, alert: SecurityAlert) -> None:
        notice = Notice(
            kind=KIND_SECURITY,
            template=alert.template,
            subject=alert.subject,
            eventKey=SECURITY_EVENT_KEY_FORMAT.format(auditId=alert.auditId),
            payload=alert.details,
        )
        await self.queue(recipient, notice)

    async def queueExternal(self, email: ExternalEmail) -> bool:
        return await self.outbox.queue(
            {
                "kind": email.kind,
                "channel": CHANNEL_EMAIL,
                "template": email.template,
                "to_user_id": None,
                "to_address": email.toAddress,
                "subject": email.subject,
                "payload": email.payload,
                "dedupe_key": email.dedupeKey,
            }
        )

    # When quiet hours end, if it is quiet hours now; otherwise None.
    async def quietHoursEnd(self) -> datetime | None:
        window = await self.settings.getText(SETTING_QUIET_HOURS)
        return quietUntil(nowUtc().astimezone(self.zone), window)


def recipientOf(user: User) -> Recipient:
    return Recipient(
        userId=user.id,
        email=user.email,
        phone=user.phone,
        whatsappOptedIn=user.whatsappOptInAt is not None,
        isAdmin=user.role == Role.ADMIN,
    )


# Each channel's on/off before the user chooses: as CHANNEL_DEFAULTS, except
# that a kind for admins by default is off for everyone else.
def channelDefaults(kind: str, isAdmin: bool) -> Mapping[str, bool]:
    if kind in ADMIN_DEFAULT_KINDS and not isAdmin:
        return dict.fromkeys(CHANNEL_DEFAULTS, False)
    return CHANNEL_DEFAULTS


# Each channel the recipient gets this kind on, with the address to use.
# Urgent kinds always go by email; WhatsApp needs a phone and the user's
# opt-in as well as their choice.
def routesFor(recipient: Recipient, choices: ChannelChoices) -> list[Route]:
    def wanted(channel: str) -> bool:
        return choices.saved.get(channel, choices.defaults[channel])

    routes = []
    if choices.urgent or wanted(CHANNEL_EMAIL):
        routes.append(Route(channel=CHANNEL_EMAIL, address=recipient.email))
    if recipient.phone and recipient.whatsappOptedIn and wanted(CHANNEL_WHATSAPP):
        routes.append(Route(channel=CHANNEL_WHATSAPP, address=recipient.phone))
    return routes


def rowOf(recipient: Recipient, notice: Notice, route: Route) -> dict[str, Any]:
    return {
        "kind": notice.kind,
        "channel": route.channel,
        "template": notice.template,
        "to_user_id": recipient.userId,
        "to_address": route.address,
        "subject": notice.subject,
        "payload": notice.payload,
        "dedupe_key": OUTBOX_DEDUPE_KEY_FORMAT.format(
            event=notice.eventKey, userId=recipient.userId, channel=route.channel
        ),
        "expires_at": notice.expiresAt,
    }


# When a non-urgent notice may go: at the end of quiet hours (None: now), or
# now when it would be useless by then.
def heldUntil(quietEnd: datetime | None, notice: Notice) -> datetime | None:
    if quietEnd is None or (notice.expiresAt is not None and notice.expiresAt <= quietEnd):
        return None
    return quietEnd


# The end of the quiet window "HH:MM-HH:MM" (local time, may cross midnight)
# when `now` (timezone-aware, local) is inside it; otherwise None.
def quietUntil(now: datetime, window: str) -> datetime | None:
    startText, endText = window.split(TIME_WINDOW_SEPARATOR)
    start, end = time.fromisoformat(startText), time.fromisoformat(endText)
    clock = now.timetz().replace(tzinfo=None)
    if start == end:
        return None
    crossesMidnight = start > end
    inside = (clock >= start or clock < end) if crossesMidnight else (start <= clock < end)
    if not inside:
        return None
    endToday = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    return endToday if clock < end else endToday + timedelta(days=1)
