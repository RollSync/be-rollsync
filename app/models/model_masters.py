# Master lists: customers, suppliers, films and treatments (migration
# 20261219100200). Films and treatments are keyed by their name.

from decimal import Decimal

from sqlalchemy import Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class Customer(IdMixin, TimestampMixin, Base):
    __tablename__ = "customers"

    name: Mapped[str]
    gstin: Mapped[str | None]
    contactPerson: Mapped[str | None] = mapped_column("contact_person")
    phone: Mapped[str | None]
    email: Mapped[str | None]
    city: Mapped[str | None]
    isActive: Mapped[bool] = mapped_column("is_active", default=True)


class Supplier(IdMixin, TimestampMixin, Base):
    __tablename__ = "suppliers"

    name: Mapped[str]
    gstin: Mapped[str | None]
    isActive: Mapped[bool] = mapped_column("is_active", default=True)


class Film(Base):
    __tablename__ = "films"

    name: Mapped[str] = mapped_column(primary_key=True)
    densityGCm3: Mapped[Decimal | None] = mapped_column("density_g_cm3", Numeric(4, 3))
    packingTolerancePct: Mapped[Decimal | None] = mapped_column(
        "packing_tolerance_pct", Numeric(4, 2)
    )
    isActive: Mapped[bool] = mapped_column("is_active", default=True)


class Treatment(Base):
    __tablename__ = "treatments"

    name: Mapped[str] = mapped_column(primary_key=True)
    isActive: Mapped[bool] = mapped_column("is_active", default=True)
