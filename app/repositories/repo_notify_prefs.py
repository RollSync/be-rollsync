# Notification kinds and each user's per-channel choices
# (notification_kinds, notification_prefs).

from abc import ABC, abstractmethod

from sqlalchemy import select

from app.models.model_notify import NotificationKind, NotificationPref
from app.repositories.base_repository import BaseRepository


class NotifyPrefRepositoryInf(ABC):
    @abstractmethod
    async def isUrgent(self, kind: str) -> bool: ...

    @abstractmethod
    async def choices(self, userId: int, kind: str) -> dict[str, bool]: ...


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
