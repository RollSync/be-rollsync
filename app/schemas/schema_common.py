# Shared pieces of request and response models: the base model and the
# checked string types every area uses.

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_MAX_LENGTH = 254
NAME_MAX_LENGTH = 200
TEXT_MAX_LENGTH = 500
SECRET_INPUT_MAX_LENGTH = 1024


# Field names are camelCase on the wire and in code; unknown fields are refused.
class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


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


# A user as other records show them: who did it, who changed it.
class PersonOut(ApiModel):
    id: int
    fullName: str
