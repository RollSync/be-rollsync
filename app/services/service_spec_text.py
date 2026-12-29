# A roll's spec: the key two rolls of the same spec share (film, treatment,
# micron, width), and how a spec reads in messages, lists and documents, the
# same as on the screens: "BOPP · Gloss · 20 mic · 1,000 mm", leaving out
# what isn't given (a price for "any" width).

from decimal import Decimal

from app.constants.const_specs import SPEC_MICRON_UNIT, SPEC_SEPARATOR, SPEC_WIDTH_UNIT
from app.models.model_inwards import Roll
from app.pkg.utils.numbers import groupedDecimal
from app.repositories.repo_prices import SpecKey


def specKeyOf(roll: Roll) -> SpecKey:
    return SpecKey(
        film=roll.film, treatment=roll.treatment, micron=roll.micron, widthMm=roll.widthMm
    )


# "BOPP Gloss · Corona Inside · 25 mic · 1,250 mm" for a roll.
def rollSpecText(roll: Roll) -> str:
    return specText(roll.film, roll.treatment, roll.micron, roll.widthMm)


def specText(
    film: str | None, treatment: str | None, micron: Decimal | None, widthMm: Decimal | None
) -> str:
    parts = [
        film,
        treatment,
        measured(micron, SPEC_MICRON_UNIT),
        measured(widthMm, SPEC_WIDTH_UNIT),
    ]
    return SPEC_SEPARATOR.join(part for part in parts if part)


def measured(value: Decimal | None, unit: str) -> str | None:
    return None if value is None else f"{groupedDecimal(value)} {unit}"
