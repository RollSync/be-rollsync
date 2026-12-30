# The audit log screen: filters in, entries out.

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.constants.const_audit import AuditEntity
from app.core.pagination import Page
from app.schemas.schema_common import ApiModel, PersonOut


# What GET /audit filters by. system=True keeps only entries made by the
# system (no user); it can't be combined with userId. actions: any of these
# (empty = every action).
@dataclass(frozen=True)
class AuditFilters:
    since: datetime | None = None
    until: datetime | None = None
    userId: int | None = None
    system: bool = False
    entityType: AuditEntity | None = None
    actions: tuple[str, ...] = ()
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
    # what the record is called now ("T 9001", "IN-000002", a person's name);
    # None for an area without names or a record that is gone
    entityLabel: str | None
    summary: str
    changes: dict[str, FieldChangeOut] | None
    reason: str | None
    ip: str | None


# A page of entries. recordLabel: what the record filtered on (entityType and
# entityId) is called now, even when it has no entries in the page.
class AuditPageOut(Page[AuditOut]):
    recordLabel: str | None = None
