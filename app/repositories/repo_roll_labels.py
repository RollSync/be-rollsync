# Which label each roll last had printed: the number on it and when.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.model_inwards import Roll


class RollLabelRepositoryInf(ABC):
    @abstractmethod
    async def markPrinted(self, rollIds: Sequence[int], at: datetime) -> None: ...


class RollLabelRepository(RollLabelRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # The rolls' labels now carry their current numbers. Not an edit of the
    # roll: its version and updated time stay as they are.
    async def markPrinted(self, rollIds: Sequence[int], at: datetime) -> None:
        statement = (
            update(Roll)
            .where(Roll.id.in_(rollIds))
            .values(labelRollNo=Roll.rollNo, labelPrintedAt=at)
            .execution_options(synchronize_session=False)
        )
        await self.session.execute(statement)
