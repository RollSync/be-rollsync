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
    async def open(self, alert: AlertOpen) -> int | None: ...

    @abstractmethod
    async def refresh(self, alert: AlertOpen) -> None: ...

    @abstractmethod
    async def close(self, closing: AlertClose) -> None: ...


class AlertRepository(BaseRepository[Alert], AlertRepositoryInf):
    model = Alert

    # Opens the alert and returns its id; None when one is already open for
    # the kind and subject.
    async def open(self, alert: AlertOpen) -> int | None:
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
        alertId = await self.session.scalar(statement)
        return int(alertId) if alertId is not None else None

    # The open alert's latest title and value (what it found this time).
    async def refresh(self, alert: AlertOpen) -> None:
        statement = (
            update(Alert)
            .where(
                Alert.kind == alert.kind,
                Alert.subjectKey == alert.subjectKey,
                Alert.state == ALERT_OPEN,
            )
            .values(title=alert.title, lastValue=alert.lastValue)
        )
        await self.session.execute(statement)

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
