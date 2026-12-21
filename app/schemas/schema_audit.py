# The audit log screen: filters in, entries out.

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.schemas.schema_common import ApiModel, PersonOut


# What GET /audit filters by. system=True keeps only entries made by the
# system (no user); it can't be combined with userId.
@dataclass(frozen=True)
class AuditFilters:
    since: datetime | None = None
    until: datetime | None = None
    userId: int | None = None
    system: bool = False
    entityType: str | None = None
    action: str | None = None
    entityId: int | None = None
    search: str | None = None


class AuditOut(ApiModel):
    id: int
    at: datetime
    # None = the system (a job, the command line)
    user: PersonOut | None
    action: str
    entityType: str
    entityId: int | None
    summary: str
    # {field: {"old": …, "new": …}}
    changes: dict[str, Any] | None
    ip: str | None
