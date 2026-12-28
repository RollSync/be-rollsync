# Imports every model, so relationships and the metadata see all tables. Each
# new models/model_<area>.py is imported here.

from app.models.base import Base
from app.models.model_audit import AuditLog
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Inward, InwardDraft, InwardDraftRow, Roll, RollMovement
from app.models.model_masters import Customer, Film, Supplier, Treatment
from app.models.model_notify import Alert, NotificationKind, NotificationOutbox, NotificationPref
from app.models.model_settings import AppSetting
from app.models.model_users import LoginFailure, LoginSession, User, UserMfa, UserRecoveryCode

__all__ = [
    "Alert",
    "AppSetting",
    "AuditLog",
    "Base",
    "Customer",
    "Film",
    "Hold",
    "HoldItem",
    "Inward",
    "InwardDraft",
    "InwardDraftRow",
    "LoginFailure",
    "LoginSession",
    "NotificationKind",
    "NotificationOutbox",
    "NotificationPref",
    "Roll",
    "RollMovement",
    "Supplier",
    "Treatment",
    "User",
    "UserMfa",
    "UserRecoveryCode",
]
