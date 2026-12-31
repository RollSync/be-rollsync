# Audit log actions and entity types. A new audited action adds its name here.

from enum import StrEnum
from types import MappingProxyType


# What an audit entry is about (audit_log.entity_type). The audit log screen
# filters by these, so a new audited area adds its value here.
class AuditEntity(StrEnum):
    USER = "user"
    SESSION = "session"
    CUSTOMER = "customer"
    SUPPLIER = "supplier"
    FILM = "film"
    TREATMENT = "treatment"
    SETTINGS = "settings"
    INWARD = "inward"
    ROLL = "roll"
    HOLD = "hold"
    DISPATCH = "dispatch"
    PRICE = "price"
    OFFER = "offer"
    LOAD = "load"
    COUNT = "count"
    STOCK_LEVEL = "stock_level"


ACTION_LOGIN = "auth.login"
ACTION_LOGOUT = "auth.logout"
ACTION_LOGIN_LOCKED = "auth.locked"
ACTION_CREDENTIAL_CHANGE = "auth.password_change"
ACTION_SESSION_REVOKE = "auth.session_revoke"
ACTION_MFA_ENABLE = "mfa.enable"
ACTION_MFA_RESET = "mfa.reset"
ACTION_RECOVERY_CODES = "mfa.recovery_codes"
ACTION_RECOVERY_CODE_USED = "mfa.recovery_code_used"
ACTION_USER_CREATE = "user.create"
ACTION_USER_UPDATE = "user.update"
ACTION_CREDENTIAL_RESET = "user.password_reset"
ACTION_USER_UNLOCK = "user.unlock"
ACTION_MASTER_CREATE = "master.create"
ACTION_MASTER_UPDATE = "master.update"

# The user fields whose old and new values go into an audit entry.
USER_AUDITED_FIELDS = ("email", "fullName", "role", "isActive")
ACTION_SESSION_REVOKE_OTHERS = "auth.session_revoke_others"

# The audit summary of each 2FA event.
MFA_AUDIT_SUMMARIES = MappingProxyType(
    {
        ACTION_MFA_ENABLE: "Turned on two-factor sign-in",
        ACTION_MFA_RESET: "Reset two-factor sign-in",
        ACTION_RECOVERY_CODES: "Made new recovery codes",
        ACTION_RECOVERY_CODE_USED: "Signed in with a recovery code",
    }
)

ACTION_SETTINGS_UPDATE = "settings.update"
ACTION_INWARD_CREATE = "inward.create"
ACTION_INWARD_EDIT = "inward.edit"
ACTION_INWARD_CANCEL = "inward.cancel"
ACTION_ROLL_EDIT = "roll.edit"
ACTION_ROLL_WRITE_OFF = "roll.write_off"
ACTION_ROLL_RESTORE = "roll.restore"
ACTION_HOLD_CREATE = "hold.create"
ACTION_HOLD_ADD_ROLLS = "hold.add_rolls"
ACTION_HOLD_RELEASE = "hold.release"
ACTION_HOLD_UPDATE = "hold.update"
ACTION_HOLD_EXPIRE = "hold.expire"
ACTION_DISPATCH_CREATE = "dispatch.create"
ACTION_DISPATCH_CANCEL = "dispatch.cancel"
ACTION_DISPATCH_RETURN = "dispatch.return"
ACTION_SWAP_RESOLVE = "swap.resolve"
ACTION_LOAD_OPEN = "load.open"
ACTION_LOAD_UPDATE = "load.update"
ACTION_LOAD_PLAN = "load.plan"
ACTION_LOAD_UNSCAN = "load.unscan"
ACTION_LOAD_FINISH = "load.finish"
ACTION_LOAD_FINALIZE = "load.finalize"
ACTION_LOAD_ABANDON = "load.abandon"
ACTION_COUNT_START = "count.start"
ACTION_COUNT_CLOSE = "count.close"
ACTION_COUNT_APPROVE = "count.approve"
ACTION_COUNT_CANCEL = "count.cancel"
ACTION_ROLL_FOUND = "roll.found"
ACTION_ROLL_LOCATE = "roll.locate"
# The changes to a roll's own fields its history shows (an edit, and a bay an
# approved stock count changed); its moves come from roll_movements.
ROLL_FIELD_CHANGE_ACTIONS = (ACTION_ROLL_EDIT, ACTION_ROLL_LOCATE)
ACTION_PRICE_CREATE = "price.create"
ACTION_PRICE_UPDATE = "price.update"
ACTION_PRICE_RETIRE = "price.retire"
ACTION_OFFER_CREATE = "offer.create"
ACTION_OFFER_UPDATE = "offer.update"
ACTION_OFFER_ISSUE = "offer.issue"
ACTION_OFFER_SEND = "offer.send"
ACTION_OFFER_CANCEL = "offer.cancel"
ACTION_OFFER_ACCEPT = "offer.accept"
ACTION_OFFER_EXPIRE = "offer.expire"
ACTION_LOGO_CHANGE = "settings.logo"
