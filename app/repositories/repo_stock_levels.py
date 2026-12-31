# Low-stock levels and their free stock now, read from v_stock_level_status
# (free stock is grouped per spec once, then matched with the levels), with
# when each level's low-stock alert opened.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, Boolean, Numeric, String, column, select, table

from app.constants.const_notify import ALERT_OPEN, KIND_LOW_STOCK
from app.constants.const_stock_levels import LEVEL_SUBJECT_PREFIX
from app.models.model_notify import Alert
from app.models.model_stock import StockLevel
from app.repositories.base_repository import BaseRepository

LEVEL_STATUS_VIEW = table(
    "v_stock_level_status",
    column("level_id", BigInteger),
    column("available_rolls", BigInteger),
    column("available_kg", Numeric),
    column("is_low", Boolean),
)


# A level with its free stock now, whether that is under the level, and
# when its open low-stock alert opened (None without one).
@dataclass(frozen=True)
class LevelStatus:
    level: StockLevel
    freeRolls: int
    freeKg: Decimal
    isLow: bool
    lowSince: datetime | None


# A spec pattern; a level for it may exist once among the active levels.
@dataclass(frozen=True)
class LevelSpec:
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None


class StockLevelRepositoryInf(ABC):
    @abstractmethod
    async def statuses(self, levelId: int | None = None) -> list[LevelStatus]: ...

    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> StockLevel | None: ...

    @abstractmethod
    async def specTaken(self, spec: LevelSpec, exceptId: int | None) -> bool: ...

    @abstractmethod
    async def add(self, row: StockLevel) -> StockLevel: ...

    @abstractmethod
    async def reload(self, row: StockLevel) -> StockLevel: ...


class StockLevelRepository(BaseRepository[StockLevel], StockLevelRepositoryInf):
    model = StockLevel

    # Every active level (or just one), low ones first, then by spec.
    async def statuses(self, levelId: int | None = None) -> list[LevelStatus]:
        view = LEVEL_STATUS_VIEW.c
        subject = LEVEL_SUBJECT_PREFIX + StockLevel.id.cast(String)
        statement = (
            select(StockLevel, view.available_rolls, view.available_kg, view.is_low, Alert.openedAt)
            .join(LEVEL_STATUS_VIEW, view.level_id == StockLevel.id)
            .join(
                Alert,
                (Alert.kind == KIND_LOW_STOCK)
                & (Alert.state == ALERT_OPEN)
                & (Alert.subjectKey == subject),
                isouter=True,
            )
            .order_by(view.is_low.desc(), *SPEC_ORDER)
        )
        if levelId is not None:
            statement = statement.where(StockLevel.id == levelId)
        return [statusOf(row) for row in await self.session.execute(statement)]

    async def specTaken(self, spec: LevelSpec, exceptId: int | None) -> bool:
        statement = select(StockLevel.id).where(
            StockLevel.isActive.is_(True),
            StockLevel.film.is_not_distinct_from(spec.film),
            StockLevel.treatment.is_not_distinct_from(spec.treatment),
            StockLevel.micron.is_not_distinct_from(spec.micron),
            StockLevel.widthMm.is_not_distinct_from(spec.widthMm),
        )
        if exceptId is not None:
            statement = statement.where(StockLevel.id != exceptId)
        return await self.session.scalar(statement.limit(1)) is not None


SPEC_ORDER = (
    StockLevel.film,
    StockLevel.micron.asc().nulls_last(),
    StockLevel.widthMm.asc().nulls_last(),
    StockLevel.treatment.asc().nulls_last(),
)


def statusOf(row: Any) -> LevelStatus:
    level, rolls, kg, isLow, openedAt = row
    return LevelStatus(
        level=level, freeRolls=int(rolls), freeKg=Decimal(kg), isLow=bool(isLow), lowSince=openedAt
    )
