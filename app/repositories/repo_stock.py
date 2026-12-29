# The stock sheet's lines: rolls matching the filters (the available tab)
# grouped by spec, with their count and mill weight together.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.model_inwards import Roll
from app.repositories.repo_roll_filters import filteredRolls
from app.schemas.schema_rolls import RollFilters


@dataclass(frozen=True)
class StockSpecRow:
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    rolls: int
    totalKg: Decimal


class StockRepositoryInf(ABC):
    @abstractmethod
    async def specRows(self, filters: RollFilters, limit: int) -> list[StockSpecRow]: ...


class StockRepository(StockRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # By film, treatment (none first), micron and width.
    async def specRows(self, filters: RollFilters, limit: int) -> list[StockSpecRow]:
        spec = (Roll.film, Roll.treatment, Roll.micron, Roll.widthMm)
        statement = (
            filteredRolls(
                select(*spec, func.count(), func.coalesce(func.sum(Roll.millWeightKg), 0)),
                filters,
                withTab=True,
            )
            .group_by(*spec)
            .order_by(Roll.film, Roll.treatment.asc().nulls_first(), Roll.micron, Roll.widthMm)
            .limit(limit)
        )
        return [StockSpecRow(*found) for found in await self.session.execute(statement)]
