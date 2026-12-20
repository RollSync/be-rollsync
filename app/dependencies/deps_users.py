# Builds the user service.

from typing import Annotated

from fastapi import Depends

from app.dependencies.deps_common import DbSession, getAuditService, getSessionService
from app.repositories.repo_users import LoginFailureRepository, UserRepository
from app.services.service_audit import AuditServiceInf
from app.services.service_sessions import SessionServiceInf
from app.services.service_users import UserService, UserServiceDependencies, UserServiceInf


def getUserService(
    session: DbSession,
    sessions: Annotated[SessionServiceInf, Depends(getSessionService)],
    audit: Annotated[AuditServiceInf, Depends(getAuditService)],
) -> UserServiceInf:
    return UserService(
        UserServiceDependencies(
            session=session,
            users=UserRepository(session),
            failures=LoginFailureRepository(session),
            sessions=sessions,
            audit=audit,
        )
    )
