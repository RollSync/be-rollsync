# Builds the 2FA service and its code tools.

from typing import Annotated

from fastapi import Depends

from app.constants.const_auth import TOTP_ISSUER, TOTP_VALID_WINDOW
from app.dependencies.deps_common import (
    AppSettings,
    DbSession,
    getAuditService,
    getNotifyService,
    getSessionService,
    mfaKeyOf,
)
from app.dependencies.deps_users import getUserService
from app.pkg.mfa.recovery_codes import RecoveryCodes
from app.pkg.mfa.secret_box import AesGcmSecretBox
from app.pkg.mfa.totp import TotpCodes
from app.repositories.repo_mfa import MfaRepository
from app.services.service_audit import AuditServiceInf
from app.services.service_mfa import MfaCodeTools, MfaService, MfaServiceDependencies, MfaServiceInf
from app.services.service_notify import NotifyServiceInf
from app.services.service_sessions import SessionServiceInf
from app.services.service_users import UserServiceInf


def getMfaCodeTools(settings: AppSettings) -> MfaCodeTools:
    return MfaCodeTools(
        totp=TotpCodes(issuer=TOTP_ISSUER, validWindow=TOTP_VALID_WINDOW),
        box=AesGcmSecretBox(mfaKeyOf(settings)),
        recovery=RecoveryCodes(settings.recoveryCodeHmacKey.get_secret_value().encode()),
    )


def getMfaService(
    session: DbSession,
    sessions: Annotated[SessionServiceInf, Depends(getSessionService)],
    users: Annotated[UserServiceInf, Depends(getUserService)],
    audit: Annotated[AuditServiceInf, Depends(getAuditService)],
    notify: Annotated[NotifyServiceInf, Depends(getNotifyService)],
    tools: Annotated[MfaCodeTools, Depends(getMfaCodeTools)],
) -> MfaServiceInf:
    return MfaService(
        MfaServiceDependencies(
            session=session,
            mfa=MfaRepository(session),
            sessions=sessions,
            users=users,
            audit=audit,
            notify=notify,
            tools=tools,
        )
    )
