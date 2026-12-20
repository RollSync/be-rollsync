# Base for every table, plus the id and timestamp mixins. ORM attributes are
# camelCase and map to the snake_case columns of the migrations
# (createdAt -> created_at). Ids are bigint identity, events are timestamptz
# in UTC, and updated_at is set by the app on every change.

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import BigInteger, DateTime, Identity, MetaData, Numeric, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.constants.const_db import NAMING_CONVENTION


class Base(AsyncAttrs, DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        datetime: DateTime(timezone=True),
        str: Text(),
        int: BigInteger(),
        Decimal: Numeric(),
        dict[str, Any]: JSONB(),
    }


class IdMixin:
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)


class CreatedAtMixin:
    createdAt: Mapped[datetime] = mapped_column("created_at", server_default=func.now())


class TimestampMixin(CreatedAtMixin):
    updatedAt: Mapped[datetime] = mapped_column(
        "updated_at", server_default=func.now(), onupdate=func.now()
    )
