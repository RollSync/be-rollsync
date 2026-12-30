# Turns any exception into an AppException. This is the only place that knows
# about library exceptions (FastAPI, Starlette, Pydantic, SQLAlchemy, Postgres).

from typing import Any

from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import DataError, DBAPIError
from starlette.exceptions import HTTPException

from app.core.errors.base import AppException
from app.core.errors.domain import ConflictError, InternalError, ResourceNotFound, ValidationError
from app.core.errors.http import (
    BodyTooLarge,
    FileTooLarge,
    Forbidden,
    MethodNotAllowed,
    Unauthorized,
)
from app.core.errors.postgres import PostgresErrors
from app.pkg.utils.text import pluralOf

HTTP_STATUS_ERRORS: dict[int, type[AppException]] = {
    401: Unauthorized,
    403: Forbidden,
    404: ResourceNotFound,
    405: MethodNotAllowed,
    413: FileTooLarge,
}
# A value the database can't hold: a number or id out of range, or a character
# text can't store (NUL). The request sent it, so it is the client's to fix.
BAD_VALUE_MESSAGE = "A value is out of range or has characters that aren't allowed"


# Pydantic's error type for a ValueError raised by a validator.
VALUE_ERROR_TYPE = "value_error"


# Pydantic's decimal limits in plain words: the error type -> the limit in its
# context and the message (one, many).
DECIMAL_LIMIT_MESSAGES: dict[str, tuple[str, tuple[str, str]]] = {
    "decimal_max_places": (
        "decimal_places",
        ("Use at most {count} decimal place", "Use at most {count} decimal places"),
    ),
    "decimal_max_digits": (
        "max_digits",
        ("Use at most {count} digit", "Use at most {count} digits"),
    ),
    "decimal_whole_digits": (
        "whole_digits",
        (
            "Use at most {count} digit before the decimal point",
            "Use at most {count} digits before the decimal point",
        ),
    ),
}


# Pydantic's text for a value that isn't of the type asked for, in plain words.
TYPE_MESSAGES: dict[str, str] = {
    "decimal_parsing": "Enter a number",
    "date_from_datetime_parsing": "Enter a valid date",
}


class ErrorMapper:
    # Map an exception to the error the client sees. Unknown exceptions become
    # a plain internal error: their text never reaches the client.
    def toAppException(self, exc: Exception) -> AppException:
        if isinstance(exc, AppException):
            return exc
        if isinstance(exc, RequestValidationError | PydanticValidationError):
            return self.fromValidation(exc)
        if isinstance(exc, HTTPException):
            return self.fromHttp(exc)
        if isinstance(exc, DBAPIError):
            return self.fromDatabase(exc)
        return InternalError()

    # Request or model validation: list each bad field and why.
    def fromValidation(self, exc: RequestValidationError | PydanticValidationError) -> AppException:
        details = [
            {"field": self.fieldPath(error["loc"]), "reason": self.reasonOf(error)}
            for error in exc.errors()
        ]
        return ValidationError(data={"errors": details})

    # A validator's own message as written ("Enter a valid email address"),
    # without Pydantic's "Value error, " in front; Pydantic's text otherwise.
    def reasonOf(self, error: Any) -> str:
        if error["type"] == VALUE_ERROR_TYPE:
            return str(error["ctx"]["error"])
        if error["type"] in DECIMAL_LIMIT_MESSAGES:
            limit, forms = DECIMAL_LIMIT_MESSAGES[error["type"]]
            return pluralOf(int(error["ctx"][limit]), forms)
        return TYPE_MESSAGES.get(error["type"], str(error["msg"]))

    # Errors FastAPI raises itself, such as an unknown path or method.
    def fromHttp(self, exc: HTTPException) -> AppException:
        if isinstance(exc, BodyTooLarge):
            return FileTooLarge.overLimit(exc.maxMb)
        errorClass = HTTP_STATUS_ERRORS.get(exc.status_code)
        if errorClass is not None:
            return errorClass()
        if exc.status_code < 500:
            return ValidationError(str(exc.detail))
        return InternalError()

    # Postgres refusals that mean "someone else got there first" or "try
    # again", and values the database can't hold (the driver or Postgres).
    def fromDatabase(self, exc: DBAPIError) -> AppException:
        if PostgresErrors.isConflict(exc) or PostgresErrors.isRetryable(exc):
            return ConflictError()
        if isinstance(exc, DataError):
            return ValidationError(BAD_VALUE_MESSAGE)
        return InternalError()

    # "body.items.0.rollNo" from Pydantic's location tuple.
    def fieldPath(self, location: tuple[int | str, ...]) -> str:
        return ".".join(str(part) for part in location)
