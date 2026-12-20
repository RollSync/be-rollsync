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
