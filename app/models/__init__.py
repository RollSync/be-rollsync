# Imports every model, so relationships and the metadata see all tables. Each
# new models/model_<area>.py is imported here.

from app.models.base import Base
from app.models.model_audit import AuditLog
from app.models.model_masters import Customer, Film, Supplier, Treatment
from app.models.model_notify import NotificationOutbox
from app.models.model_settings import AppSetting
from app.models.model_users import LoginFailure, LoginSession, User, UserMfa, UserRecoveryCode

__all__ = [
    "AppSetting",
    "AuditLog",
    "Base",
    "Customer",
    "Film",
    "LoginFailure",
    "LoginSession",
    "NotificationOutbox",
    "Supplier",
    "Treatment",
    "User",
    "UserMfa",
    "UserRecoveryCode",
]
