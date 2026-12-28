# Roll labels: the sizes offered (from settings), the limits of one PDF and
# the request that prints them.

from typing import Annotated

from pydantic import Field

from app.constants.const_labels import LABEL_MAX_COPIES, LABEL_MAX_ROLLS
from app.schemas.schema_common import ApiModel, ShortText, UniqueIds


class LabelSizeOut(ApiModel):
    # as the setting writes it and POST /labels/pdf takes it: "100x50"
    key: str
    widthMm: int
    heightMm: int


class LabelRulesOut(ApiModel):
    sizes: list[LabelSizeOut]
    defaultSize: str
    maxRolls: int
    maxCopies: int
    # rolls x copies
    maxLabels: int


# One label per roll (times copies), in the order given. size None = the
# default size.
class LabelPrintIn(ApiModel):
    rollIds: Annotated[UniqueIds, Field(min_length=1, max_length=LABEL_MAX_ROLLS)]
    size: ShortText | None = None
    copies: Annotated[int, Field(ge=1, le=LABEL_MAX_COPIES)] = 1
