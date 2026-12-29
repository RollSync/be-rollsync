# The one check every date range makes: its end can't come before its start.

from datetime import date

from app.constants.const_dates import DATES_REVERSED
from app.core.errors.domain import ValidationError


# Raises ValidationError (on endField) when both dates are given and the end
# is before the start.
def ensureDateOrder(start: date | None, end: date | None, endField: str) -> None:
    if start is not None and end is not None and end < start:
        raise ValidationError.ofField(endField, DATES_REVERSED)
