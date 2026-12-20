# The email outbox (notification_outbox).

from abc import ABC, abstractmethod
from typing import Any, cast

from sqlalchemy import Table
from sqlalchemy.dialects.postgresql import insert

from app.models.model_notify import NotificationOutbox
from app.repositories.base_repository import BaseRepository


class OutboxRepositoryInf(ABC):
    @abstractmethod
    async def queue(self, values: dict[str, Any]) -> None: ...


class OutboxRepository(BaseRepository[NotificationOutbox], OutboxRepositoryInf):
    model = NotificationOutbox

    # Queue one email (column name -> value). The same dedupe_key is never queued twice.
    async def queue(self, values: dict[str, Any]) -> None:
        statement = insert(cast(Table, NotificationOutbox.__table__)).values(**values)
        await self.session.execute(statement.on_conflict_do_nothing(index_elements=["dedupe_key"]))
