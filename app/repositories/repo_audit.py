# The audit log (append-only): adding entries and reading them back a page at a time.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy import ColumnElement, func, select

from app.core.pagination import PageParams, PageResult
from app.models.model_audit import AuditLog
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository
from app.schemas.schema_audit import AuditFilters


# One entry with the name of the user who made it (None for the system).
@dataclass(frozen=True)
class AuditRow:
    entry: AuditLog
    userName: str | None


class AuditRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: AuditLog) -> AuditLog: ...

    @abstractmethod
    async def pageEntries(
        self, filters: AuditFilters, params: PageParams
    ) -> PageResult[AuditRow]: ...


class AuditRepository(BaseRepository[AuditLog], AuditRepositoryInf):
    model = AuditLog

    # Newest first.
    async def pageEntries(self, filters: AuditFilters, params: PageParams) -> PageResult[AuditRow]:
        conditions = conditionsOf(filters)
        statement = (
            select(AuditLog, User.fullName)
            .outerjoin(User, User.id == AuditLog.userId)
            .where(*conditions)
            .order_by(AuditLog.at.desc(), AuditLog.id.desc())
        )
        countStatement = select(func.count()).select_from(AuditLog).where(*conditions)
        total = await self.session.scalar(countStatement) or 0
        rows = await self.session.execute(statement.limit(params.limit).offset(params.offset))
        items = [AuditRow(entry=entry, userName=name) for entry, name in rows]
        return PageResult(items=items, total=total)


def conditionsOf(filters: AuditFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.since is not None:
        conditions.append(AuditLog.at >= filters.since)
    if filters.until is not None:
        conditions.append(AuditLog.at < filters.until)
    if filters.system:
        conditions.append(AuditLog.userId.is_(None))
    elif filters.userId is not None:
        conditions.append(AuditLog.userId == filters.userId)
    if filters.entityType:
        conditions.append(AuditLog.entityType == filters.entityType)
    if filters.entityId is not None:
        conditions.append(AuditLog.entityId == filters.entityId)
    if filters.action:
        conditions.append(AuditLog.action == filters.action)
    if filters.search:
        conditions.append(AuditLog.summary.ilike(f"%{escapeLike(filters.search)}%"))
    return conditions


# Search text is matched literally: % and _ are not wildcards.
def escapeLike(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
