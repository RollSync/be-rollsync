# The settings screen: every setting with its rule, and a change of several at once.

from datetime import datetime
from typing import Annotated, Any

from pydantic import Field

from app.schemas.schema_common import ApiModel, PersonOut

MAX_SETTINGS_PER_CHANGE = 50


class SettingOut(ApiModel):
    key: str
    value: Any
    description: str
    # int, number, bool, text, time, timeWindow, choice or list (of texts)
    kind: str
    minimum: float | None
    maximum: float | None
    # text: the longest value; list: the longest item
    maxLength: int | None
    # list: the most items
    maxItems: int | None
    choices: list[str]
    # text: may be left empty
    optional: bool
    updatedAt: datetime
    updatedBy: PersonOut | None


# The most recent change by a person ("Last changed by … on …").
class LastChangeOut(ApiModel):
    at: datetime
    by: PersonOut


class SettingsOut(ApiModel):
    items: list[SettingOut]
    lastChange: LastChangeOut | None


# key -> new value. Keys left out keep their value.
class SettingsUpdateIn(ApiModel):
    values: Annotated[dict[str, Any], Field(min_length=1, max_length=MAX_SETTINGS_PER_CHANGE)]
