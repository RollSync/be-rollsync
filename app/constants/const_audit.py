# Audit log actions and entity types. A new audited action adds its name here.

from types import MappingProxyType

ENTITY_USER = "user"
ENTITY_SESSION = "session"
ENTITY_CUSTOMER = "customer"
ENTITY_SUPPLIER = "supplier"
ENTITY_FILM = "film"
ENTITY_TREATMENT = "treatment"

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

ENTITY_SETTINGS = "settings"
ACTION_SETTINGS_UPDATE = "settings.update"
