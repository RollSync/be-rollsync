# Password, session-token and 2FA key rules (system design §11).

MIN_PASSWORD_LENGTH = 10
# bcrypt ignores everything past 72 bytes, so longer passwords are refused.
BCRYPT_MAX_BYTES = 72
BCRYPT_ROUNDS = 12

SESSION_TOKEN_BYTES = 32

# The 2FA secret box uses AES-256-GCM.
AES_KEY_BYTES = 32
RECOVERY_CODE_KEY_MIN_LENGTH = 32
