# Packing: the rolls of a hold (or chosen rolls) with what the scale should
# read, the weights saved so far, and the request that saves new weights.

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from app.constants.const_packing import PACKING_MAX_WEIGHTS
from app.constants.const_rolls import RollStatus, WeighStage, WeightBasis
from app.schemas.schema_common import ApiModel, Kilograms, PersonOut, Version
from app.schemas.schema_rolls import RollScaleCheckOut


# The hold being packed.
class PackingHoldOut(ApiModel):
    id: int
    holdNo: str
    customerName: str


# One roll to weigh. expectedKg is what the scale should read (the mill
# weight, plus the core when the mill weighed the film only), so the screen can
# show the difference while a weight is typed.
class PackingRowOut(ApiModel):
    rollId: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    locationCode: str | None
    status: RollStatus
    millWeightKg: Decimal
    millWeightBasis: WeightBasis
    coreWeightKg: Decimal | None
    expectedKg: Decimal
    scaleWeightKg: Decimal | None
    scaleWeighedAt: datetime | None
    scaleWeighedBy: PersonOut | None
    scaleWeighedStage: WeighStage | None
    # None until weighed
    scaleCheck: RollScaleCheckOut | None
    version: int


# The rolls to weigh (in roll-number order), how many are weighed, and the
# warning limit (dispatch_variance_warn_pct). canSave: the caller may pack.
class PackingOut(ApiModel):
    hold: PackingHoldOut | None
    rows: list[PackingRowOut]
    weighedCount: int
    limitPct: Decimal
    canSave: bool
    # weights one save may carry
    maxWeights: int


class PackingWeightIn(ApiModel):
    rollId: Annotated[int, Field(gt=0)]
    version: Version
    scaleWeightKg: Kilograms


# Scale weights to save, each at the version the screen read.
class PackingWeightsIn(ApiModel):
    holdId: Annotated[int, Field(gt=0)] | None = None
    weights: Annotated[list[PackingWeightIn], Field(min_length=1, max_length=PACKING_MAX_WEIGHTS)]
