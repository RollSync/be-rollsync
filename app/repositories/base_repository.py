# The reads and writes every repository needs, written once. Repositories run
# SQL only and never commit: the service decides when a transaction ends.

from collections.abc import Sequence
from typing import Any, ClassVar, cast

from sqlalchemy import ColumnElement, CursorResult, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageParams, PageResult
from app.models.base import Base

# A select of any columns, as the query-building helpers return them.
type AnySelect = Select[*tuple[Any, ...]]


# A subclass names its model: class RollRepository(BaseRepository[Roll]): model = Roll
class BaseRepository[ModelT: Base]:
    model: ClassVar[type[Any]]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # The row with this primary key, or None. forUpdate locks it until the transaction ends.
    async def get(
        self, rowId: int | str | tuple[int, int], forUpdate: bool = False
    ) -> ModelT | None:
        row: ModelT | None = await self.session.get(self.model, rowId, with_for_update=forUpdate)
        return row

    async def list(
        self, *conditions: ColumnElement[bool], orderBy: Sequence[Any] = ()
    ) -> Sequence[ModelT]:
        statement = select(self.model).where(*conditions).order_by(*orderBy)
        return (await self.session.scalars(statement)).all()

    # One page of the statement's rows, plus the count of all its rows.
    async def page(self, statement: Select[Any], params: PageParams) -> PageResult[ModelT]:
        countStatement = select(func.count()).select_from(statement.order_by(None).subquery())
        total = await self.session.scalar(countStatement) or 0
        rows = await self.session.scalars(statement.limit(params.limit).offset(params.offset))
        return PageResult(items=rows.all(), total=total)

    # Add the row and flush, so its new id is known. The caller's transaction commits.
    async def add(self, row: ModelT) -> ModelT:
        self.session.add(row)
        await self.session.flush()
        return row

    # Write pending changes and read the row back, so it holds what the
    # database stored (rounded numbers, server-set times).
    async def reload(self, row: ModelT) -> ModelT:
        await self.session.flush()
        await self.session.refresh(row)
        return row


# How many rows an UPDATE or DELETE touched.
def rowCount(result: Any) -> int:
    return cast(CursorResult[Any], result).rowcount


# A LIKE pattern matching text anywhere: % and _ in the search are matched
# literally, not as wildcards.
def containsPattern(text: str) -> str:
    return f"%{likeEscaped(text)}%"


# A LIKE pattern matching text at the start ("A" matches "A-07").
def prefixPattern(text: str) -> str:
    return f"{likeEscaped(text)}%"


def likeEscaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
