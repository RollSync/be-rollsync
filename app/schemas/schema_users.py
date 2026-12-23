from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import model_validator

from app.schemas.schema_common import ApiModel, Email, Name

RoleName = Literal["admin", "staff", "viewer"]


class UserOut(ApiModel):
    id: int
    email: str
    fullName: str
    role: str
    isActive: bool
    mustChangePassword: bool
    mfaEnabled: bool
    # set while too many wrong passwords keep the user from signing in
    lockedUntil: datetime | None
    lastLoginAt: datetime | None
    createdAt: datetime


class UserCreateIn(ApiModel):
    email: Email
    fullName: Name
    role: RoleName


# The new user, and their temporary password (shown once).
class UserCreatedOut(ApiModel):
    user: UserOut
    temporaryPassword: str


# Fields not sent stay as they are; none of them can be cleared.
class UserUpdateIn(ApiModel):
    email: Email | None = None
    fullName: Name | None = None
    role: RoleName | None = None
    isActive: bool | None = None

    @model_validator(mode="after")
    def noNulls(self) -> "UserUpdateIn":
        cleared = [name for name in self.model_fields_set if getattr(self, name) is None]
        if cleared:
            raise ValueError(f"These can't be empty: {', '.join(sorted(cleared))}")
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        return self


class TemporaryPasswordOut(ApiModel):
    temporaryPassword: str


class UnlockOut(ApiModel):
    cleared: int


class RolePermissionOut(ApiModel):
    area: str
    permission: str


class RoleOut(ApiModel):
    role: str
    permissions: list[RolePermissionOut]


class RoleList(ApiModel):
    items: list[RoleOut]


# Filters of the users list. Blank means "any".
@dataclass(frozen=True)
class UserFilters:
    search: str | None = None
    role: str | None = None
    isActive: bool | None = None
