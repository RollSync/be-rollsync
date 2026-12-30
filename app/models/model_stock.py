# Low-stock levels and month-end stock snapshots (migration 20261219101300).

from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TimestampMixin


# A minimum of free stock for a spec pattern (None = any).
class StockLevel(IdMixin, TimestampMixin, Base):
    __tablename__ = "stock_levels"

    film: Mapped[str | None] = mapped_column(ForeignKey("films.name"))
    treatment: Mapped[str | None] = mapped_column(ForeignKey("treatments.name"))
    micron: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal | None] = mapped_column("width_mm", Numeric(6, 1))
    minKg: Mapped[Decimal | None] = mapped_column("min_kg", Numeric(11, 2))
    minRolls: Mapped[int | None] = mapped_column("min_rolls", Integer)
    isActive: Mapped[bool] = mapped_column("is_active", server_default="true")
    notes: Mapped[str | None]
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, server_default="1")


# Closing stock of one spec and status at a month end, written once.
class StockSnapshot(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "stock_snapshots"

    periodEnd: Mapped[datetime] = mapped_column("period_end")
    film: Mapped[str]
    treatment: Mapped[str | None]
    micron: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal] = mapped_column("width_mm", Numeric(6, 1))
    status: Mapped[str]
    rolls: Mapped[int] = mapped_column(Integer)
    millKg: Mapped[Decimal] = mapped_column("mill_kg", Numeric(14, 2))
    scaleKg: Mapped[Decimal | None] = mapped_column("scale_kg", Numeric(14, 2))
    scaleRolls: Mapped[int] = mapped_column("scale_rolls", Integer, server_default="0")
