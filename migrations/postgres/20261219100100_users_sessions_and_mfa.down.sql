-- Removes recovery codes, 2FA secrets, sessions and users.
DROP TABLE IF EXISTS user_recovery_codes;
DROP TABLE IF EXISTS user_mfa;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS users;
