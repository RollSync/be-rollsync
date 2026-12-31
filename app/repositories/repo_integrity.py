# What the hourly integrity check finds: rolls whose status disagrees with
# their holds, dispatches, movements, loading lists or swaps
# (v_integrity_issues). Normal use leaves it empty.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy import column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

INTEGRITY_VIEW = table(
    "v_integrity_issues", column("roll_id"), column("roll_no"), column("status"), column("issue")
)


# One roll and what is wrong with it.
@dataclass(frozen=True)
class IntegrityIssue:
    rollId: int
    rollNo: str
    status: str
    issue: str


class IntegrityRepositoryInf(ABC):
    @abstractmethod
    async def issues(self) -> list[IntegrityIssue]: ...


class IntegrityRepository(IntegrityRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def issues(self) -> list[IntegrityIssue]:
        view = INTEGRITY_VIEW.c
        statement = select(view.roll_id, view.roll_no, view.status, view.issue).order_by(
            view.issue, view.roll_no
        )
        return [IntegrityIssue(*row) for row in await self.session.execute(statement)]
