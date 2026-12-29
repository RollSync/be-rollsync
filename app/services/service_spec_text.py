# How a roll spec reads in messages, lists and documents: "BOPP Gloss 20 mic
# 1000 mm", leaving out what isn't given (a price for "any" width).

from decimal import Decimal

from app.constants.const_specs import SPEC_MICRON_UNIT, SPEC_SEPARATOR, SPEC_WIDTH_UNIT
from app.pkg.utils.numbers import plainDecimal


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
    return None if value is None else f"{plainDecimal(value)}{SPEC_SEPARATOR}{unit}"
