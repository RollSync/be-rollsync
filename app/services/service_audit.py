# Writes the audit log. Called inside the caller's transaction, so an entry
# exists exactly when the change it describes was saved.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.core.auth import Actor
from app.models.model_audit import AuditLog
from app.repositories.repo_audit import AuditRepositoryInf


@dataclass(frozen=True)
class AuditEntry:
    action: str
    entityType: str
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
