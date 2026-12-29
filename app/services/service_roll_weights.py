# A roll's weights as the screens use them: what the scale should read, how
# far a weighing is from it, and the weight a sale goes by.

from decimal import Decimal

from app.constants.const_rolls import WeightBasis
from app.models.model_inwards import Roll
from app.schemas.schema_rolls import RollScaleCheckOut
from app.services.service_roll_fields import ScaleFacts, expectedScaleKg, scaleDifference


# What the scale should read for this roll.
def expectedKgOf(roll: Roll) -> Decimal:
    return expectedScaleKg(roll.millWeightKg, roll.coreWeightKg, WeightBasis(roll.millWeightBasis))


# The weight a dispatch or an offer goes by unless typed: the scale's when the
# roll was weighed, else what the scale should read.
def saleKgOf(roll: Roll) -> Decimal:
    return roll.scaleWeightKg if roll.scaleWeightKg is not None else expectedKgOf(roll)


# How far the weighing is from what the scale should read; None until weighed.
def scaleCheckOf(roll: Roll, limitPct: Decimal) -> RollScaleCheckOut | None:
    if roll.scaleWeightKg is None:
        return None
    facts = ScaleFacts(
        scaleKg=roll.scaleWeightKg,
        millKg=roll.millWeightKg,
        coreKg=roll.coreWeightKg,
        basis=WeightBasis(roll.millWeightBasis),
    )
    difference = scaleDifference(facts)
    return RollScaleCheckOut(
        expectedKg=difference.expectedKg,
        differenceKg=difference.differenceKg,
        percent=difference.percent,
        limitPct=limitPct,
        beyondLimit=difference.percent > limitPct,
    )
