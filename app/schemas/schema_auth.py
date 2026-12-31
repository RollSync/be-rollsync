from datetime import datetime

from pydantic import model_validator

from app.constants.const_auth import MfaMode
from app.schemas.schema_common import ApiModel, Email, SecretInput, SixDigitCode


class LoginIn(ApiModel):
    email: Email
    password: SecretInput


# The signed-in user, their permissions (the frontend shows buttons by
# permission, never by role name) and how far signing in has got.
class MeOut(ApiModel):
    id: int
    email: str
    fullName: str
    role: str
    permissions: list[str]
    stage: str
    mfaEnabled: bool
    # Who needs 2FA (off, optional, admins, everyone): the Account screen
    # hides 2FA while it is off.
    mfaMode: MfaMode


class ChangePasswordIn(ApiModel):
    currentPassword: SecretInput
    newPassword: SecretInput


class SessionOut(ApiModel):
    id: int
    device: str | None
    ip: str | None
    createdAt: datetime
    lastSeenAt: datetime
    isCurrent: bool


class SessionList(ApiModel):
    items: list[SessionOut]


class RevokedOut(ApiModel):
    revoked: int


class MfaSetupOut(ApiModel):
    secret: str
    otpauthUri: str


class MfaCodeIn(ApiModel):
    code: SixDigitCode


# The second step of signing in: a code from the app, or one recovery code.
class MfaVerifyIn(ApiModel):
    code: SixDigitCode | None = None
    recoveryCode: SecretInput | None = None

    @model_validator(mode="after")
    def exactlyOne(self) -> "MfaVerifyIn":
        if (self.code is None) == (self.recoveryCode is None):
            raise ValueError("Send either code or recoveryCode")
        return self


class RecoveryCodesOut(ApiModel):
    codes: list[str]
