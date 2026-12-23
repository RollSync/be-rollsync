# The audit log screen: filters in, entries out.

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.constants.const_audit import AuditEntity
from app.schemas.schema_common import ApiModel, PersonOut


# What GET /audit filters by. system=True keeps only entries made by the
# system (no user); it can't be combined with userId.
@dataclass(frozen=True)
class AuditFilters:
    since: datetime | None = None
    until: datetime | None = None
    userId: int | None = None
    system: bool = False
    entityType: AuditEntity | None = None
    action: str | None = None
    entityId: int | None = None
    search: str | None = None


# One changed field: its value before and after (None when there was none).
class FieldChangeOut(ApiModel):
    old: Any
    new: Any


class AuditOut(ApiModel):
    id: int
    at: datetime
    # None = the system (a job, the command line)
    user: PersonOut | None
    action: str
    entityType: AuditEntity
    entityId: int | None
    summary: str
    changes: dict[str, FieldChangeOut] | None
    ip: str | None
