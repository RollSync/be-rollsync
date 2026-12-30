# Low-stock levels (design 35): a minimum of free (available) stock for a
# spec pattern. Film is always given; a blank treatment, micron or width means
# any. A level has a minimum in kg, in rolls, or both.

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import Field, model_validator

from app.constants.const_stock_levels import LEVEL_NEEDS_MINIMUM, LevelState
from app.schemas.schema_common import ApiModel, PatchModel, ShortText, Version

Micron = Annotated[Decimal, Field(gt=0, lt=1000, max_digits=5, decimal_places=1)]
Width = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=1)]
MinKg = Annotated[Decimal, Field(gt=0, max_digits=11, decimal_places=2)]
MinRolls = Annotated[int, Field(gt=0, le=100000)]


class StockLevelIn(ApiModel):
    film: str
    treatment: str | None = None
    micron: Micron | None = None
    widthMm: Width | None = None
    minKg: MinKg | None = None
    minRolls: MinRolls | None = None
    notes: ShortText | None = None

    @model_validator(mode="after")
    def checkMinimum(self) -> "StockLevelIn":
        if self.minKg is None and self.minRolls is None:
            raise ValueError(LEVEL_NEEDS_MINIMUM)
        return self


# Change a level; sent nulls clear the field (film can't be cleared). The
# level must still have a minimum afterwards.
class StockLevelUpdateIn(PatchModel):
    version: Version
    film: str | None = None
    treatment: str | None = None
    micron: Micron | None = None
    widthMm: Width | None = None
    minKg: MinKg | None = None
    minRolls: MinRolls | None = None
    notes: ShortText | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"treatment", "micron", "widthMm", "minKg", "minRolls", "notes"}

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version"}


# A level with free stock now. state: low or ok, worked out live; lowSince:
# when its low-stock alert opened (None while it is ok, or before the hourly
# check has seen it low).
class StockLevelOut(ApiModel):
    id: int
    film: str
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    minKg: Decimal | None
    minRolls: int | None
    notes: str | None
    freeKg: Decimal
    freeRolls: int
    state: LevelState
    lowSince: datetime | None
    version: int


# Every active level, low ones first, with the counts for the All / Low / OK
# tabs. recoverMarginPct: a low alert closes when free stock is back this far
# above the level; checkEveryMinutes: how often the alert job runs.
class StockLevelListOut(ApiModel):
    items: list[StockLevelOut]
    total: int
    low: int
    ok: int
    recoverMarginPct: Decimal
    checkEveryMinutes: int
    canManage: bool
