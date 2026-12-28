# "Send once until it recovers": one open alert per kind and subject (a
# unique index), opened when a condition starts and closed when it clears.

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, update
from sqlalchemy.dialects.postgresql import insert

from app.constants.const_notify import ALERT_CLOSED, ALERT_OPEN
from app.models.model_notify import Alert
from app.repositories.base_repository import BaseRepository


@dataclass(frozen=True)
class AlertOpen:
    kind: str
    subjectKey: str
    title: str
    lastValue: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AlertClose:
    kinds: tuple[str, ...]
    subjectKey: str
    at: datetime


class AlertRepositoryInf(ABC):
    @abstractmethod
    async def open(self, alert: AlertOpen) -> bool: ...

    @abstractmethod
    async def close(self, closing: AlertClose) -> None: ...


class AlertRepository(BaseRepository[Alert], AlertRepositoryInf):
    model = Alert

    # Opens the alert; False when one is already open for the kind and subject.
    async def open(self, alert: AlertOpen) -> bool:
        statement = (
            insert(cast(Table, Alert.__table__))
            .values(
                kind=alert.kind,
                subject_key=alert.subjectKey,
                title=alert.title,
                last_value=alert.lastValue,
            )
            .on_conflict_do_nothing(
                index_elements=["kind", "subject_key"], index_where=Alert.state == ALERT_OPEN
            )
            .returning(Alert.__table__.c.id)
        )
        return (await self.session.execute(statement)).first() is not None

    async def close(self, closing: AlertClose) -> None:
        statement = (
            update(Alert)
            .where(
                Alert.kind.in_(closing.kinds),
                Alert.subjectKey == closing.subjectKey,
                Alert.state == ALERT_OPEN,
            )
            .values(state=ALERT_CLOSED, closedAt=closing.at)
        )
        await self.session.execute(statement)
