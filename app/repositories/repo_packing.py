# Rolls as the packing screen and sheet read them: each with who weighed it,
# in roll-number order.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.models.model_holds import HoldItem
from app.models.model_inwards import Roll
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository
from app.repositories.repo_roll_filters import openItemOf


# A roll to weigh and who last weighed it.
@dataclass(frozen=True)
class PackingRow:
    roll: Roll
    weighedByName: str | None


class PackingRepositoryInf(ABC):
    @abstractmethod
    async def heldRows(self, holdId: int) -> list[PackingRow]: ...

    @abstractmethod
    async def rowsOf(self, rollIds: Sequence[int]) -> list[PackingRow]: ...


class PackingRepository(BaseRepository[Roll], PackingRepositoryInf):
    model = Roll

    # The rolls in the hold now.
    async def heldRows(self, holdId: int) -> list[PackingRow]:
        statement = rowSelect().join(HoldItem, openItemOf(Roll.id)).where(HoldItem.holdId == holdId)
        return await self.rowsFor(statement)

    # The rolls with these ids (missing ids are left out).
    async def rowsOf(self, rollIds: Sequence[int]) -> list[PackingRow]:
        return await self.rowsFor(rowSelect().where(Roll.id.in_(rollIds)))

    async def rowsFor(self, statement: Any) -> list[PackingRow]:
        ordered = statement.order_by(Roll.rollNoKey, Roll.id).execution_options(
            populate_existing=True
        )
        return [PackingRow(*found) for found in await self.session.execute(ordered)]


def rowSelect() -> Any:
    return select(Roll, User.fullName).outerjoin(User, User.id == Roll.scaleWeighedBy)
