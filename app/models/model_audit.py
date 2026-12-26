# The append-only audit log (migration 20261219101100). The database refuses
# any UPDATE or DELETE on it.

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, func
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_log"

    at: Mapped[datetime] = mapped_column(server_default=func.now())
    userId: Mapped[int | None] = mapped_column("user_id", ForeignKey("users.id"))
    action: Mapped[str]
    entityType: Mapped[str] = mapped_column("entity_type")
    entityId: Mapped[int | None] = mapped_column("entity_id")
    summary: Mapped[str]
    changes: Mapped[dict[str, Any] | None]
    # why, when the person had to say (migration 20261226100000)
    reason: Mapped[str | None]
    ip: Mapped[Any] = mapped_column(INET, nullable=True)
