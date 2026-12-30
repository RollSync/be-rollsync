from collections.abc import Sequence
from dataclasses import dataclass

from app.core.errors.base import AppException


# One field's problem, as clients read it in data.errors.
@dataclass(frozen=True)
class FieldProblem:
    field: str
    reason: str


class ValidationError(AppException):
    code = "VALIDATION_ERROR"
    httpStatus = 400
    defaultMessage = "Some fields are not valid"

    # A refusal naming every bad field (at least one); the message is the
    # first one's reason.
    @classmethod
    def ofFields(cls, problems: Sequence[FieldProblem]) -> "ValidationError":
        errors = [{"field": problem.field, "reason": problem.reason} for problem in problems]
        return cls(problems[0].reason, data={"errors": errors})

    @classmethod
    def ofField(cls, field: str, reason: str) -> "ValidationError":
        return cls.ofFields([FieldProblem(field, reason)])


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

    # Raises when the screen sent an older version than the record has now
    # (data.version: the version now).
    @classmethod
    def ensureCurrent(cls, current: int, sent: int) -> None:
        if current != sent:
            raise cls(data={"version": current})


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


# Some of the rolls asked for can't be used (taken, not available, gone).
# data.rolls lists each with why; nothing was saved.
class RollsUnavailable(AppException):
    code = "ROLLS_UNAVAILABLE"
    httpStatus = 409
    defaultMessage = "Some of these rolls can't be used"


# A scanned roll is the same spec as a held roll not loaded yet: the phone
# asks why it goes in its place and sends the scan again. data is the swap
# check (the scanned roll, the held one, the spec); nothing was saved.
class SwapCheckRequired(AppException):
    code = "SWAP_CHECK_REQUIRED"
    httpStatus = 409
    defaultMessage = "This roll isn't on the hold: check the swap"
