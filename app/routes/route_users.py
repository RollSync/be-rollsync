# The admin's Users screen: list, add, change, reset password, unlock, reset
# 2FA, and the role table.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.pagination import Page, PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require, requireStepUp
from app.dependencies.deps_mfa import getMfaService
from app.dependencies.deps_users import getUserService
from app.schemas.schema_users import (
    RoleList,
    RoleName,
    TemporaryPasswordOut,
    UnlockOut,
    UserCreatedOut,
    UserCreateIn,
    UserFilters,
    UserOut,
    UserUpdateIn,
)
from app.services.service_mfa import MfaServiceInf
from app.services.service_users import UserChange, UserServiceInf

router = APIRouter(tags=["users"])

UserService = Annotated[UserServiceInf, Depends(getUserService)]
ManageUsers = Annotated[AuthContext, Depends(require(Permission.MANAGE_USERS))]
ManageUsersStepUp = Annotated[AuthContext, Depends(requireStepUp(Permission.MANAGE_USERS))]


@router.get("/users", dependencies=[Depends(require(Permission.MANAGE_USERS))])
async def listUsers(
    service: UserService,
    params: Annotated[PageParams, Depends(pageParams)],
    search: str | None = None,
    role: RoleName | None = None,
    isActive: bool | None = None,
) -> RestResponse[Page[UserOut]]:
    filters = UserFilters(search=search, role=role, isActive=isActive)
    return sendSuccessResponse(await service.listUsers(filters, params))


# Add a user; data.temporaryPassword is shown once.
@router.post("/users")
async def createUser(
    body: UserCreateIn, context: ManageUsersStepUp, service: UserService
) -> RestResponse[UserCreatedOut]:
    return sendSuccessResponse(await service.createUser(context.actor(), body))


@router.patch("/users/{userId}")
async def updateUser(
    userId: int, body: UserUpdateIn, context: ManageUsersStepUp, service: UserService
) -> RestResponse[UserOut]:
    change = UserChange(userId=userId, body=body)
    return sendSuccessResponse(await service.updateUser(context.actor(), change))


# A new temporary password (shown once); the user is signed out everywhere.
@router.post("/users/{userId}/reset-password")
async def resetPassword(
    userId: int, context: ManageUsersStepUp, service: UserService
) -> RestResponse[TemporaryPasswordOut]:
    return sendSuccessResponse(await service.resetPassword(context.actor(), userId))


# Clear failed-login locks on the user's email.
@router.post("/users/{userId}/unlock")
async def unlockUser(
    userId: int, context: ManageUsers, service: UserService
) -> RestResponse[UnlockOut]:
    return sendSuccessResponse(await service.unlock(context.actor(), userId))


# Turn off the user's 2FA (lost phone); they set it up again at next sign-in.
@router.post("/users/{userId}/2fa/reset")
async def resetUserMfa(
    userId: int,
    context: Annotated[AuthContext, Depends(requireStepUp(Permission.RESET_MFA))],
    service: Annotated[MfaServiceInf, Depends(getMfaService)],
) -> RestResponse[None]:
    await service.resetForUser(context.actor(), userId)
    return sendSuccessResponse()


@router.get("/roles", dependencies=[Depends(require(Permission.MANAGE_USERS))])
async def listRoles(service: UserService) -> RestResponse[RoleList]:
    return sendSuccessResponse(service.listRoles())
