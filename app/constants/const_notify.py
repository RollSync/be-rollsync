# Notification kinds (rows of notification_kinds) the code queues.
KIND_SECURITY = "security"

# Subject of the email a user gets when their account signs in from a new
# browser or network (system design §11).
SUBJECT_NEW_DEVICE = "New sign-in to your RollSync account"
# Subject of the email a user gets when an admin turns their 2FA off.
SUBJECT_MFA_RESET = "Two-factor sign-in was reset on your RollSync account"
# Dedupe key of a security email: one email per audit entry and recipient.
SECURITY_DEDUPE_KEY_FORMAT = "security:{auditId}:{userId}"
