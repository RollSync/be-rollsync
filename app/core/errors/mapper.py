# Turns any exception into an AppException. This is the only place that knows
# about library exceptions (FastAPI, Starlette, Pydantic, SQLAlchemy, Postgres).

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
            {"field": self.fieldPath(error["loc"]), "reason": error["msg"]}
            for error in exc.errors()
        ]
        return ValidationError(data={"errors": details})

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
