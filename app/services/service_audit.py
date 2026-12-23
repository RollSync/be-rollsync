# Writes the audit log. Called inside the caller's transaction, so an entry
# exists exactly when the change it describes was saved.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import AuditEntity
from app.core.auth import Actor
from app.core.database import transaction
from app.core.errors.domain import ValidationError
from app.core.pagination import Page, PageParams, PageResult
from app.models.model_audit import AuditLog
from app.repositories.repo_audit import AuditRepositoryInf, AuditRow
from app.schemas.schema_audit import AuditFilters, AuditOut
from app.schemas.schema_common import PersonOut


@dataclass(frozen=True)
class AuditEntry:
    action: str
    entityType: AuditEntity
    entityId: int | None
    summary: str
    changes: dict[str, Any] | None = None


class AuditServiceInf(ABC):
    @abstractmethod
    async def record(self, actor: Actor, entry: AuditEntry) -> int: ...


class AuditService(AuditServiceInf):
    def __init__(self, audit: AuditRepositoryInf) -> None:
        self.audit = audit

    # Add one entry; returns its id.
    async def record(self, actor: Actor, entry: AuditEntry) -> int:
        row = AuditLog(
            userId=actor.userId,
            ip=actor.ip,
            action=entry.action,
            entityType=entry.entityType,
            entityId=entry.entityId,
            summary=entry.summary,
            changes=entry.changes,
        )
        return (await self.audit.add(row)).id


# {field: {"old": …, "new": …}} for the fields whose value changed, as JSON values.
def changedFields(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    return {
        field: {"old": jsonValue(old.get(field)), "new": jsonValue(value)}
        for field, value in new.items()
        if old.get(field) != value
    }


# A value the JSONB column can hold: decimals and times become text.
def jsonValue(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


@dataclass(frozen=True)
class AuditLogServiceDependencies:
    session: AsyncSession
    audit: AuditRepositoryInf


class AuditLogServiceInf(ABC):
    @abstractmethod
    async def listEntries(self, filters: AuditFilters, params: PageParams) -> Page[AuditOut]: ...


# Reads the audit log for the admin's Audit log screen.
class AuditLogService(AuditLogServiceInf):
    def __init__(self, deps: AuditLogServiceDependencies) -> None:
        self.session = deps.session
        self.audit = deps.audit

    # Raises ValidationError for a filter that can't match anything sensible.
    async def listEntries(self, filters: AuditFilters, params: PageParams) -> Page[AuditOut]:
        ensureFiltersMakeSense(filters)
        async with transaction(self.session):
            result = await self.audit.pageEntries(filters, params)
        items = [toAuditOut(row) for row in result.items]
        return Page[AuditOut].build(PageResult(items=items, total=result.total), params)


def ensureFiltersMakeSense(filters: AuditFilters) -> None:
    if filters.system and filters.userId is not None:
        raise fieldError("userId", "Choose a user or the system, not both")
    if filters.since and filters.until and filters.since >= filters.until:
        raise fieldError("until", "Must be after the start")


def fieldError(field: str, reason: str) -> ValidationError:
    return ValidationError(reason, data={"errors": [{"field": field, "reason": reason}]})


def toAuditOut(row: AuditRow) -> AuditOut:
    entry = row.entry
    user = None
    if entry.userId is not None:
        user = PersonOut(id=entry.userId, fullName=row.userName or "")
    return AuditOut(
        id=entry.id,
        at=entry.at,
        user=user,
        action=entry.action,
        entityType=AuditEntity(entry.entityType),
        entityId=entry.entityId,
        summary=entry.summary,
        changes=entry.changes,
        ip=str(entry.ip) if entry.ip is not None else None,
    )
