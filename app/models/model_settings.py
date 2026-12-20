# Settings an admin changes at run time (migration 20261219100300).

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    description: Mapped[str]
    updatedBy: Mapped[int | None] = mapped_column("updated_by", ForeignKey("users.id"))
    updatedAt: Mapped[datetime] = mapped_column("updated_at", server_default=func.now())
