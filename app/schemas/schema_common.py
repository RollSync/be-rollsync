# Shared pieces of request and response models: the base model and the
# checked string types every area uses.

import re
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_MAX_LENGTH = 254
NAME_MAX_LENGTH = 200
TEXT_MAX_LENGTH = 500
NOTHING_TO_CHANGE = "Send at least one field to change"
REPEATED_IDS = "The same item is listed more than once"
SECRET_INPUT_MAX_LENGTH = 1024


# Field names are camelCase on the wire and in code; unknown fields are refused.
class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# A PATCH body: fields not sent stay as they are; only `optional` fields may be
# sent as null (to clear them), and at least one field must be sent besides
# the control fields (the version read, a reason).
class PatchModel(ApiModel):
    @model_validator(mode="after")
    def checkSentFields(self) -> "PatchModel":
        if not set(self.model_fields_set) - self.controlFields():
            raise ValueError(NOTHING_TO_CHANGE)
        required = set(self.model_fields_set) - self.clearableFields()
        cleared = sorted(name for name in required if getattr(self, name) is None)
        if cleared:
            raise ValueError(f"These can't be empty: {', '.join(cleared)}")
        return self

    @classmethod
    def clearableFields(cls) -> set[str]:
        return set()

    @classmethod
    def controlFields(cls) -> set[str]:
        return set()


# Fields a PATCH body sent, with their values (fields not sent are left out).
def sentFields(model: BaseModel) -> dict[str, object]:
    return model.model_dump(exclude_unset=True)


def normalizeEmail(value: str) -> str:
    if not EMAIL_PATTERN.match(value):
        raise ValueError("Enter a valid email address")
    return value.lower()


Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=EMAIL_MAX_LENGTH),
    AfterValidator(normalizeEmail),
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_MAX_LENGTH)
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=TEXT_MAX_LENGTH)]
# Passwords and codes are never trimmed: spaces are allowed in passwords.
SecretInput = Annotated[str, StringConstraints(min_length=1, max_length=SECRET_INPUT_MAX_LENGTH)]
SixDigitCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]
# The version of a record an edit was based on (refused when it is stale).
Version = Annotated[int, Field(gt=0)]
# Why someone did something (required where it is asked for).
Reason = Annotated[ShortText, StringConstraints(min_length=1)]
# A weight typed in kg: more than 0, two decimals (NUMERIC(9, 2)).
Kilograms = Annotated[Decimal, Field(gt=0, max_digits=9, decimal_places=2)]
# A rate in rupees per kg before GST: more than 0, two decimals (NUMERIC(10, 2)).
RupeesPerKg = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


def uniqueIds(ids: list[int]) -> list[int]:
    if len(set(ids)) < len(ids):
        raise ValueError(REPEATED_IDS)
    return ids


# Record ids, each listed once.
UniqueIds = Annotated[list[Annotated[int, Field(gt=0)]], AfterValidator(uniqueIds)]


# A user as other records show them: who did it, who changed it.
class PersonOut(ApiModel):
    id: int
    fullName: str


# A record named in another one, such as the supplier of an inward.
class NamedRefOut(ApiModel):
    id: int
    name: str
