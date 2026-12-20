-- Removes recovery codes, 2FA secrets, failed-login counters, sessions and users.
DROP TABLE IF EXISTS user_recovery_codes;
DROP TABLE IF EXISTS user_mfa;
DROP TABLE IF EXISTS login_failures;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS users;
