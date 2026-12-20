import base64

import pytest

from app.core.config import Settings


# A blank optional line in .env (MIGRATION_DATABASE_URL=) means "not set".
def testBlankOptionalSettingsCountAsNotSet() -> None:
    settings = Settings(
        _env_file=None,
        publicUrl="http://localhost:5173",
        databaseUrl="postgresql+asyncpg://u:p@localhost:5432/db",
        migrationDatabaseUrl="",
        smtpPassword="",
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
    )
    assert settings.migrationDatabaseUrl is None
    assert settings.smtpPassword is None


# Every setting is read from its UPPER_SNAKE env var, digits included (S3_BUCKET).
def testEnvVarsFillCamelCaseSettings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3_BUCKET", "rollsync-local")
    monkeypatch.setenv("FILE_STORE", "s3")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    settings = Settings(
        _env_file=None,
        publicUrl="http://localhost:5173",
        databaseUrl="postgresql+asyncpg://u:p@localhost:5432/db",
        mfaEncryptionKey=base64.b64encode(bytes(32)).decode(),
        recoveryCodeHmacKey="test-recovery-code-key-0123456789abcdef",
        openrouterApiKey="test",
    )
    assert (settings.s3Bucket, settings.fileStore, settings.smtpStarttls) == (
        "rollsync-local",
        "s3",
        False,
    )
