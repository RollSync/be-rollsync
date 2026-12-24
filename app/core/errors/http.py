from starlette.exceptions import HTTPException
from starlette.status import HTTP_413_CONTENT_TOO_LARGE

from app.constants.const_files import UPLOAD_TOO_LARGE
from app.core.errors.base import AppException


class Unauthorized(AppException):
    code = "UNAUTHORIZED"
    httpStatus = 401
    defaultMessage = "Sign in to continue"


class Forbidden(AppException):
    code = "FORBIDDEN"
    httpStatus = 403
    defaultMessage = "You don't have access to this"


class MethodNotAllowed(AppException):
    code = "METHOD_NOT_ALLOWED"
    httpStatus = 405
    defaultMessage = "This method is not allowed here"


class ServiceUnavailable(AppException):
    code = "SERVICE_UNAVAILABLE"
    httpStatus = 503
    defaultMessage = "The service is not available right now"


# Too many attempts. data.retryAfterSeconds says when to try again.
class RateLimited(AppException):
    code = "RATE_LIMITED"
    httpStatus = 429
    defaultMessage = "Too many attempts. Try again later"


# The request or file is bigger than the server accepts (MAX_UPLOAD_MB).
# data.maxMb says the limit when it is known.
class FileTooLarge(AppException):
    code = "FILE_TOO_LARGE"
    httpStatus = 413
    defaultMessage = "This file is larger than the server accepts"

    # The message and data for a known limit (MAX_UPLOAD_MB).
    @classmethod
    def overLimit(cls, maxMb: int) -> "FileTooLarge":
        return cls(UPLOAD_TOO_LARGE.format(maxMb=maxMb), data={"maxMb": maxMb})


# Raised by the body size limit while a request is read. An HTTPException so
# FastAPI passes it on from body parsing untouched; rendered as FileTooLarge.
class BodyTooLarge(HTTPException):
    def __init__(self, maxMb: int) -> None:
        super().__init__(HTTP_413_CONTENT_TOO_LARGE)
        self.maxMb = maxMb
