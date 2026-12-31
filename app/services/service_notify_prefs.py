# My email alerts: what each user chooses to get, per kind and channel, and a
# test email to check messages reach them. Urgent kinds are always emailed;
# admin-only kinds are hidden from other roles.

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_notify import (
    ADMIN_ONLY_KINDS,
    CHANNEL_DEFAULTS,
    CHANNEL_EMAIL,
    KIND_TEST,
    SUBJECT_TEST,
    TEMPLATE_TEST,
    TEST_EMAIL_WINDOW_SECONDS,
    TEST_EVENT_KEY_FORMAT,
    TEST_EVENT_MINUTE_FORMAT,
    UNCHOOSABLE_KINDS,
)
from app.constants.const_settings import (
    SETTING_DIGEST_ENABLED,
    SETTING_DIGEST_TIME,
    SETTING_EMAIL_FROM,
    SETTING_QUIET_HOURS,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import FieldProblem, ValidationError
from app.core.errors.http import RateLimited
from app.core.permissions import Role
from app.models.model_notify import NotificationKind
from app.pkg.utils.time import formatRfc3339, nowUtc
from app.repositories.repo_notify_prefs import ChannelChoice, NotifyPrefRepositoryInf
from app.schemas.schema_notify import (
    ChannelChoiceIn,
    ChannelChoiceOut,
    NotifyKindOut,
    NotifyPrefsOut,
    TestEmailOut,
)
from app.services.service_notify import Notice, NotifyServiceInf, Recipient, channelDefaults
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class NotifyPrefsServiceDependencies:
    session: AsyncSession
    prefs: NotifyPrefRepositoryInf
    settings: SettingsServiceInf
    notify: NotifyServiceInf
    liveChannels: frozenset[str]


# The kinds a user may choose, and what they chose before.
@dataclass(frozen=True)
class ChoiceFacts:
    kinds: Mapping[str, NotificationKind]
    saved: Mapping[tuple[str, str], bool]
    isAdmin: bool


class NotifyPrefsServiceInf(ABC):
    @abstractmethod
    async def getPrefs(self, context: AuthContext) -> NotifyPrefsOut: ...

    @abstractmethod
    async def updatePrefs(
        self, context: AuthContext, choices: Sequence[ChannelChoiceIn]
    ) -> NotifyPrefsOut: ...

    @abstractmethod
    async def sendTestEmail(self, context: AuthContext) -> TestEmailOut: ...


class NotifyPrefsService(NotifyPrefsServiceInf):
    def __init__(self, deps: NotifyPrefsServiceDependencies) -> None:
        self.session = deps.session
        self.prefs = deps.prefs
        self.settings = deps.settings
        self.notify = deps.notify
        self.channels = [channel for channel in CHANNEL_DEFAULTS if channel in deps.liveChannels]

    async def getPrefs(self, context: AuthContext) -> NotifyPrefsOut:
        async with transaction(self.session):
            facts = await self.choiceFacts(context)
            return NotifyPrefsOut(
                to=context.email,
                sender=await self.settings.getText(SETTING_EMAIL_FROM),
                channels=self.channels,
                digestTime=await self.settings.getText(SETTING_DIGEST_TIME),
                digestEnabled=await self.settings.getBool(SETTING_DIGEST_ENABLED),
                quietHours=await self.settings.getText(SETTING_QUIET_HOURS),
                kinds=[self.kindOut(kind, facts) for kind in facts.kinds.values()],
            )

    # Save the user's choices. Raises ValidationError (every bad choice listed
    # in data.errors) and saves nothing when any choice can't be made.
    async def updatePrefs(
        self, context: AuthContext, choices: Sequence[ChannelChoiceIn]
    ) -> NotifyPrefsOut:
        async with transaction(self.session):
            facts = await self.choiceFacts(context)
            problems = ChoiceRules(facts.kinds, self.channels).problemsIn(choices)
            if problems:
                raise ValidationError.ofFields(problems)
            saved = [
                ChannelChoice(kind=item.kind, channel=item.channel, enabled=item.enabled)
                for item in choices
            ]
            await self.prefs.saveChoices(context.userId, saved, nowUtc())
        return await self.getPrefs(context)

    # Queue a test email to the user's own address, sent at once even in quiet
    # hours. Raises RateLimited when one was already sent this minute.
    async def sendTestEmail(self, context: AuthContext) -> TestEmailOut:
        now = nowUtc()
        notice = Notice(
            kind=KIND_TEST,
            template=TEMPLATE_TEST,
            subject=SUBJECT_TEST,
            eventKey=TEST_EVENT_KEY_FORMAT.format(
                userId=context.userId, minute=now.strftime(TEST_EVENT_MINUTE_FORMAT)
            ),
            payload={"at": formatRfc3339(now)},
        )
        async with transaction(self.session):
            queued = await self.notify.queue(
                Recipient(userId=context.userId, email=context.email), notice
            )
        if queued == 0:
            raise RateLimited(
                "You can send one test email a minute",
                data={"retryAfterSeconds": TEST_EMAIL_WINDOW_SECONDS - now.second},
            )
        return TestEmailOut(to=context.email)

    async def choiceFacts(self, context: AuthContext) -> ChoiceFacts:
        kinds = {
            kind.kind: kind
            for kind in await self.prefs.listKinds()
            if isChoosable(kind.kind, context.role)
        }
        saved = {
            (choice.kind, choice.channel): choice.enabled
            for choice in await self.prefs.allChoices(context.userId)
        }
        return ChoiceFacts(kinds=kinds, saved=saved, isAdmin=context.role == Role.ADMIN)

    def kindOut(self, kind: NotificationKind, facts: ChoiceFacts) -> NotifyKindOut:
        defaults = channelDefaults(kind.kind, facts.isAdmin)
        choices = []
        for channel in self.channels:
            locked = isLocked(kind, channel)
            enabled = locked or facts.saved.get((kind.kind, channel), defaults[channel])
            choices.append(ChannelChoiceOut(channel=channel, enabled=enabled, locked=locked))
        return NotifyKindOut(
            kind=kind.kind, description=kind.description, urgent=kind.isUrgent, choices=choices
        )


def isChoosable(kind: str, role: Role) -> bool:
    if kind in UNCHOOSABLE_KINDS:
        return False
    return role == Role.ADMIN or kind not in ADMIN_ONLY_KINDS


# Urgent kinds always go by email (the same rule the outbox routing applies).
def isLocked(kind: NotificationKind, channel: str) -> bool:
    return kind.isUrgent and channel == CHANNEL_EMAIL


# What a user may choose: the kinds they see and the live channels.
@dataclass(frozen=True)
class ChoiceRules:
    kinds: Mapping[str, NotificationKind]
    channels: Sequence[str]

    # One problem per choice that can't be saved.
    def problemsIn(self, choices: Sequence[ChannelChoiceIn]) -> list[FieldProblem]:
        problems = []
        seen: set[tuple[str, str]] = set()
        for index, item in enumerate(choices):
            reason = self.problemWith(item)
            if reason is None and (item.kind, item.channel) in seen:
                reason = "This alert and channel are listed twice"
            seen.add((item.kind, item.channel))
            if reason is not None:
                problems.append(FieldProblem(f"choices.{index}", reason))
        return problems

    def problemWith(self, item: ChannelChoiceIn) -> str | None:
        kind = self.kinds.get(item.kind)
        if kind is None:
            return "Unknown alert type"
        if item.channel not in self.channels:
            return "This channel isn't available"
        if isLocked(kind, item.channel) and not item.enabled:
            return "Urgent alerts are always emailed"
        return None
