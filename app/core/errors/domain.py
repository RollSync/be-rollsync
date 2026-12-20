from app.core.errors.base import AppException


class ValidationError(AppException):
    code = "VALIDATION_ERROR"
    httpStatus = 400
    defaultMessage = "Some fields are not valid"


class ResourceNotFound(AppException):
    code = "RESOURCE_NOT_FOUND"
    httpStatus = 404
    defaultMessage = "Not found"


# Someone else saved the same thing first, or changed it while this request
# ran. Nothing was saved; the user can reload and try again.
class ConflictError(AppException):
    code = "CONFLICT"
    httpStatus = 409
    defaultMessage = "This was changed by someone else. Reload and try again"


class InternalError(AppException):
    code = "INTERNAL_SERVER_ERROR"
    httpStatus = 500
    defaultMessage = "Something went wrong"


# A migration stopped halfway earlier, so the database must be fixed by hand
# before any other migration runs.
class MigrationDirty(AppException):
    code = "MIGRATION_DIRTY"
    httpStatus = 500
    defaultMessage = "The database is marked dirty by an interrupted migration"


# A risky action needs a 2FA code typed in the last few minutes. The client asks
# for a code (POST /auth/2fa/step-up) and repeats the same request.
class StepUpRequired(AppException):
    code = "STEP_UP_REQUIRED"
    httpStatus = 403
    defaultMessage = "Enter a code from your authenticator app to continue"
