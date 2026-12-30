# Password, session-token and 2FA key rules (system design §11).

from enum import StrEnum

MIN_PASSWORD_LENGTH = 10
# bcrypt ignores everything past 72 bytes, so longer passwords are refused.
BCRYPT_MAX_BYTES = 72
BCRYPT_ROUNDS = 12

SESSION_TOKEN_BYTES = 32

# The 2FA secret box uses AES-256-GCM.
AES_KEY_BYTES = 32
RECOVERY_CODE_KEY_MIN_LENGTH = 32

# Lockout: 5 wrong passwords for one email from one IP lock that pair for 15
# minutes. The count restarts when the last failure is older than the window.
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_MINUTES = 15
LOGIN_FAILURE_WINDOW_MINUTES = 15

# Login attempts per IP per minute (kept in the API's memory). The whole
# warehouse shares one public IP, and ten people never sign in within a minute.
LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SECONDS = 60


# Who needs 2FA at sign-in (the mfa_mode setting): no one (codes are never
# asked, even from users who set it up), anyone who chooses to, admins (they
# must set it up; others may), or everyone.
class MfaMode(StrEnum):
    OFF = "off"
    OPTIONAL = "optional"
    ADMINS = "admins"
    EVERYONE = "everyone"


# A half-signed-in session (password accepted, waiting for the 2FA code).
MFA_PENDING_MINUTES = 5
# Wrong 2FA codes in one session before it ends.
MFA_MAX_FAILURES = 5
# One 30-second step either side is accepted (a phone clock that is a little off).
TOTP_VALID_WINDOW = 1
TOTP_ISSUER = "RollSync"
RECOVERY_CODE_COUNT = 10

# last_seen_at is written at most this often per session: a scanner sends up
# to 10 requests a second.
LAST_SEEN_WRITE_SECONDS = 60

# An admin sign-in is from a new device when no session of theirs in this many
# days had the same browser and network.
NEW_DEVICE_LOOKBACK_DAYS = 90
NEW_DEVICE_IPV4_PREFIX = 24
NEW_DEVICE_IPV6_PREFIX = 64

# Length (in random bytes) of a temporary password an admin hands over.
TEMPORARY_PASSWORD_BYTES = 12

SESSION_COOKIE_PATH = "/"

# The address failed logins are counted under when the client address is
# unknown (login_failures.ip can't be null).
UNKNOWN_CLIENT_IP = "::"

# Ended sessions are kept this long, so the new-device check can still compare
# with them (it must stay >= NEW_DEVICE_LOOKBACK_DAYS), then deleted.
SESSION_RETENTION_DAYS = 90
# A sign-in that never finished its 2FA step is deleted after this many hours.
PENDING_SESSION_RETENTION_HOURS = 24
# Failed-login rows with no failure (and no lock) in this many hours are deleted.
LOGIN_FAILURE_RETENTION_HOURS = 24
