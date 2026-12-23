# Notification kinds and each user's per-channel choices
# (notification_kinds, notification_prefs).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import Table, select
from sqlalchemy.dialects.postgresql import insert

from app.models.model_notify import NotificationKind, NotificationPref
from app.repositories.base_repository import BaseRepository


# One saved choice: the user wants (or doesn't want) a kind on a channel.
@dataclass(frozen=True)
class ChannelChoice:
    kind: str
    channel: str
    enabled: bool


class NotifyPrefRepositoryInf(ABC):
    @abstractmethod
    async def isUrgent(self, kind: str) -> bool: ...

    @abstractmethod
    async def choices(self, userId: int, kind: str) -> dict[str, bool]: ...

    @abstractmethod
    async def listKinds(self) -> Sequence[NotificationKind]: ...

    @abstractmethod
    async def allChoices(self, userId: int) -> Sequence[ChannelChoice]: ...

    @abstractmethod
    async def saveChoices(
        self, userId: int, choices: Sequence[ChannelChoice], now: datetime
    ) -> None: ...


class NotifyPrefRepository(BaseRepository[NotificationPref], NotifyPrefRepositoryInf):
    model = NotificationPref

    # Whether the kind is urgent (sent at once, and always by email). False for
    # an unknown kind, which the outbox's foreign key refuses anyway.
    async def isUrgent(self, kind: str) -> bool:
        statement = select(NotificationKind.isUrgent).where(NotificationKind.kind == kind)
        return bool(await self.session.scalar(statement))

    # The user's saved choice per channel for this kind (channel -> on/off).
    # A channel with no row is missing from the result.
    async def choices(self, userId: int, kind: str) -> dict[str, bool]:
        statement = select(NotificationPref.channel, NotificationPref.enabled).where(
            NotificationPref.userId == userId, NotificationPref.kind == kind
        )
        return {channel: enabled for channel, enabled in (await self.session.execute(statement))}

    # Every kind, urgent ones first.
    async def listKinds(self) -> Sequence[NotificationKind]:
        statement = select(NotificationKind).order_by(
            NotificationKind.isUrgent.desc(), NotificationKind.kind
        )
        return (await self.session.scalars(statement)).all()

    # Every choice the user has saved.
    async def allChoices(self, userId: int) -> Sequence[ChannelChoice]:
        statement = select(
            NotificationPref.kind, NotificationPref.channel, NotificationPref.enabled
        ).where(NotificationPref.userId == userId)
        return [
            ChannelChoice(kind=kind, channel=channel, enabled=enabled)
            for kind, channel, enabled in await self.session.execute(statement)
        ]

    # Save the choices, replacing any earlier choice for the same kind and channel.
    async def saveChoices(
        self, userId: int, choices: Sequence[ChannelChoice], now: datetime
    ) -> None:
        rows = [
            {
                "user_id": userId,
                "kind": choice.kind,
                "channel": choice.channel,
                "enabled": choice.enabled,
                "updated_at": now,
            }
            for choice in choices
        ]
        statement = insert(cast(Table, NotificationPref.__table__)).values(rows)
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=["user_id", "kind", "channel"],
                set_={
                    "enabled": statement.excluded.enabled,
                    "updated_at": statement.excluded.updated_at,
                },
            )
        )
